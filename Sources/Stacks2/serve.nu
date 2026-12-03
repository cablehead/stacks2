# The panel's server: http-nu, built into Stacks2, answers every stacks://
# request with this closure, on Stacks2's own store (xs-ffi/src/http.rs).
# For now it serves panel.html as the app did itself; the panel's parts move
# here one at a time ("Stacks2 as a pipeline").
const PANEL = path self panel.html
{|req|
  match $req.path {
    "/" | "" => { open --raw $PANEL | metadata set { merge {'http.response': {headers: {content-type: "text/html; charset=utf-8"}}} } }
    _ => { "No such page" | metadata set { merge {'http.response': {status: 404}} } }
  }
}
