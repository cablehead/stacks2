# Answers every stacks:// request from Stacks2's panel. http-nu runs it
# inside the app, on Stacks2's store (xs-ffi/src/http.rs). It serves
# panel.html at /, and the Stellar stylesheet it links at /stellar.css.
const PANEL = path self panel.html
const STELLAR = path self stellar.css
{|req|
  match $req.path {
    "/" | "" => { open --raw $PANEL | metadata set { merge {'http.response': {headers: {content-type: "text/html; charset=utf-8"}}} } }
    "/stellar.css" => { open --raw $STELLAR | metadata set { merge {'http.response': {headers: {content-type: "text/css; charset=utf-8"}}} } }
    _ => { "No such page" | metadata set { merge {'http.response': {status: 404}} } }
  }
}
