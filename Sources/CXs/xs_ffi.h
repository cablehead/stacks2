// xs, built into Stacks2: the C interface of xs-ffi/src/lib.rs.
// Every char * returned is freed with xs_free_string, bytes with xs_free_bytes.
#include <stddef.h>
#include <stdint.h>

// NULL once open, or an error message.
char *xs_open(const char *path);
// The appended frame as JSON, or {"error": ...}. query: "ttl=last:1" or "".
char *xs_append(const char *topic, const char *query, const char *meta_json,
                const uint8_t *body, size_t len);
// Frames as a JSON array, or {"error": ...}. query: as the HTTP read, or "".
char *xs_read(const char *query);
// CAS bytes, or NULL with *err set.
uint8_t *xs_cas(const char *hash, size_t *len, char **err);

// Each frame as a JSON line, then NULL once when the follow ends.
typedef void (*xs_line)(void *ctx, const char *json);
uint64_t xs_follow(const char *query, xs_line line, void *ctx);
void xs_follow_stop(uint64_t id);

// Loads the Nushell script at path, to answer stacks:// requests. Call once, after xs_open.
// NULL once loaded, or an error message.
char *xs_http_load(const char *path);

// Each piece's kind: the head as JSON {"status", "headers"}, then the body's
// pieces, then the end. An error message ends an answer instead.
enum { XS_HTTP_HEAD = 0, XS_HTTP_BODY = 1, XS_HTTP_END = 2, XS_HTTP_ERROR = 3 };

// Called on an xs thread for each piece. data is valid only during the call.
typedef void (*xs_http_piece)(void *ctx, int32_t kind, const uint8_t *data, size_t len);

// Answers one request through piece, passing ctx back. url: the path and query.
// headers_json: a JSON object. An id for xs_http_cancel.
uint64_t xs_http_request(const char *method, const char *url, const char *headers_json,
                         const uint8_t *body, size_t len, xs_http_piece piece, void *ctx);

// piece is not called again for this request.
void xs_http_cancel(uint64_t id);

void xs_close(void);
void xs_free_string(char *s);
void xs_free_bytes(uint8_t *ptr, size_t len);
