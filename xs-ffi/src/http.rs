//! http-nu, built into Stacks2 beside xs. The panel's `stacks://` requests
//! are answered by a Nushell script bundled with the app, run by http-nu on
//! the store `xs_open` opened, in this process: nothing listens on a port.
//! An answer comes back in pieces, as it is made, so a stream (Datastar's
//! `/sse`) reaches the page as it goes.

use std::ffi::{c_char, c_void};
use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{Arc, Mutex, OnceLock};

use arc_swap::ArcSwap;
use bytes::Bytes;
use http_body_util::{BodyExt, Full};
use http_nu::engine::{script_to_engine, HttpNuOptions};
use http_nu::handler::{handle, AppConfig};
use http_nu::Engine;
use tokio::sync::oneshot;

use crate::{open, out, text};

struct Http {
    engine: Arc<ArcSwap<Engine>>,
    config: Arc<AppConfig>,
}

static HTTP: OnceLock<Http> = OnceLock::new();
static CANCELS: OnceLock<Mutex<std::collections::HashMap<u64, oneshot::Sender<()>>>> = OnceLock::new();
static NEXT: AtomicU64 = AtomicU64::new(1);

fn cancels() -> &'static Mutex<std::collections::HashMap<u64, oneshot::Sender<()>>> {
    CANCELS.get_or_init(|| Mutex::new(std::collections::HashMap::new()))
}

/// Loads the http-nu script at `path` on the open store (`xs_open` first).
/// Returns NULL once loaded, or an error message (free it).
#[no_mangle]
pub extern "C" fn xs_http_load(path: *const c_char) -> *mut c_char {
    match load(PathBuf::from(text(path))) {
        Ok(()) => std::ptr::null_mut(),
        Err(e) => out(e),
    }
}

fn load(path: PathBuf) -> Result<(), String> {
    if HTTP.get().is_some() {
        return Err("the script is already loaded".into());
    }
    let o = open()?;
    let script = std::fs::read_to_string(&path).map_err(|e| format!("could not read {}: {e}", path.display()))?;
    let _inside = o.runtime.enter();
    let mut base = Engine::new().map_err(|e| format!("could not start http-nu: {e}"))?;
    base.add_custom_commands().map_err(|e| e.to_string())?;
    base.set_http_nu_const(&HttpNuOptions { datastar: true, ..Default::default() }).map_err(|e| e.to_string())?;
    let store = http_nu::store::Store::from_inner(o.store.clone(), path.parent().map(PathBuf::from).unwrap_or_default());
    store.configure_engine(&mut base).map_err(|e| e.to_string())?;
    base.set_signals(Arc::new(AtomicBool::new(false)));
    let engine = script_to_engine(&base, &script, Some(&path)).ok_or_else(|| format!("{} did not load: see the log", path.display()))?;
    let config = AppConfig { trusted_proxies: vec![], datastar: true, datastar_rocket: false, dev: false };
    let _ = HTTP.set(Http { engine: Arc::new(ArcSwap::from_pointee(engine)), config: Arc::new(config) });
    Ok(())
}

/// What an answer's pieces are, in order, to the callback.
pub const XS_HTTP_HEAD: i32 = 0; // JSON {"status": 200, "headers": {"name": "value"}}
pub const XS_HTTP_BODY: i32 = 1; // a piece of the body
pub const XS_HTTP_END: i32 = 2; // nothing more
pub const XS_HTTP_ERROR: i32 = 3; // text saying what went wrong; nothing more

/// Called on one of xs's threads, once per piece. `data` is only valid
/// during the call.
pub type XsHttpCallback = extern "C" fn(ctx: *mut c_void, kind: i32, data: *const u8, len: usize);

struct Ctx(*mut c_void);
// The caller's context goes back to the caller's callback; xs never reads it.
unsafe impl Send for Ctx {}
unsafe impl Sync for Ctx {}

/// Starts answering one request: `method`, `url` (its path and query are
/// what the script sees), `headers` as a JSON object, and the body. Returns
/// an id for `xs_http_cancel`. The callback gets the head, the body's
/// pieces, then the end, or an error.
#[no_mangle]
pub extern "C" fn xs_http_request(
    method: *const c_char,
    url: *const c_char,
    headers: *const c_char,
    body: *const u8,
    body_len: usize,
    callback: XsHttpCallback,
    ctx: *mut c_void,
) -> u64 {
    let id = NEXT.fetch_add(1, Ordering::Relaxed);
    let ctx = Ctx(ctx);
    let send = move |ctx: &Ctx, kind: i32, data: &[u8]| callback(ctx.0, kind, data.as_ptr(), data.len());
    let (Ok(o), Some(h)) = (open(), HTTP.get()) else {
        send(&ctx, XS_HTTP_ERROR, b"the store isn't open, or no script is loaded");
        return id;
    };
    let body = if body.is_null() || body_len == 0 { Vec::new() } else { unsafe { std::slice::from_raw_parts(body, body_len) }.to_vec() };
    let mut req = hyper::Request::builder().method(text(method).as_str()).uri(text(url));
    if let Ok(serde_json::Value::Object(map)) = serde_json::from_str::<serde_json::Value>(&text(headers)) {
        for (k, v) in map {
            if let Some(v) = v.as_str() {
                req = req.header(k, v);
            }
        }
    }
    let req = match req.body(Full::new(Bytes::from(body))) {
        Ok(req) => req,
        Err(e) => {
            send(&ctx, XS_HTTP_ERROR, e.to_string().as_bytes());
            return id;
        }
    };
    let (stop, stopped) = oneshot::channel::<()>();
    cancels().lock().unwrap().insert(id, stop);
    let (engine, config) = (h.engine.clone(), h.config.clone());
    o.runtime.spawn(async move {
        let answer = async {
            let resp = handle(engine, None, config, req).await.map_err(|e| e.to_string())?;
            let head = serde_json::json!({
                "status": resp.status().as_u16(),
                "headers": resp.headers().iter().map(|(k, v)| (k.as_str().to_string(), serde_json::Value::from(v.to_str().unwrap_or("")))).collect::<serde_json::Map<String, serde_json::Value>>(),
            });
            send(&ctx, XS_HTTP_HEAD, head.to_string().as_bytes());
            let mut body = resp.into_body();
            while let Some(frame) = body.frame().await {
                let frame = frame.map_err(|e| e.to_string())?;
                if let Some(data) = frame.data_ref() {
                    send(&ctx, XS_HTTP_BODY, data);
                }
            }
            Ok::<(), String>(())
        };
        // Cancelled (the page went away): the answer is dropped, which ends
        // the script's stream; the callback hears nothing more.
        tokio::select! {
            r = answer => match r {
                Ok(()) => send(&ctx, XS_HTTP_END, b""),
                Err(e) => send(&ctx, XS_HTTP_ERROR, e.as_bytes()),
            },
            _ = stopped => {}
        }
        cancels().lock().unwrap().remove(&id);
    });
    id
}

/// Stops answering request `id`: its callback is called no more.
#[no_mangle]
pub extern "C" fn xs_http_cancel(id: u64) {
    if let Some(stop) = cancels().lock().unwrap().remove(&id) {
        let _ = stop.send(());
    }
}
