<div align="center">

# camoufox-rest

#### A REST API that runs page jobs on one shared Camoufox browser.

</div>

Clients submit a job (a URL and an operation), poll its status and fetch its
result. Every job runs in its own browser context with its own
[Camoucat](https://pypi.org/project/camoucat/) fingerprint, so jobs share no
cookies or storage, and the context is closed whether the job succeeds, fails,
times out or is cancelled by shutdown. Launch options and page scripts are not
reachable over HTTP.

The service uses only the public API of the published `camoucat` package.

## Install

Python 3.11 or newer:

```bash
pip install "camoufox-rest @ git+https://github.com/soubhi8/camoufox-rest"
python -m camoucat fetch
```

`python -m camoucat fetch` downloads the browser build the installed `camoucat`
is paired with. Without it, the first launch downloads it. On Linux, Firefox
needs its system libraries; `sudo playwright install-deps firefox` installs them.

## Usage

Every bind, including loopback, requires an explicitly configured
`CAMOUFOX_REST_TOKEN` (printable ASCII without whitespace). No token is
generated or printed:

```bash
export CAMOUFOX_REST_TOKEN=$(openssl rand -hex 32)
camoufox-rest --port 8000 --concurrency 2 --timeout 30
```

| Option | Default | Meaning |
|---|---|---|
| `--host` | `127.0.0.1` | Address to bind |
| `--port` | `8000` | Port to bind |
| `--concurrency` | `2` | Jobs run at once |
| `--max-jobs` | `100` | Job records kept in memory |
| `--max-result-bytes` | `4194304` | Maximum serialized JSON bytes retained per result, including base64 images |
| `--max-requests` | `16` | Maximum concurrent HTTP request workers; excess connections are closed |
| `--timeout` | `30.0` | Seconds a running job may take, and the most a job may ask for |
| `--allow-private-networks` | off | Allow trusted jobs and per-job proxies unrestricted access, including private networks |
| `--trusted-authority HOST:PORT` | none | Advertised HTTP authority to accept; may be repeated |
| `--launch-options JSON` | `{}` | Camoufox launch options for the shared browser, e.g. `'{"humanize": true, "block_images": true}'` |

`camoufox-rest --help` prints the same list.

### The API

In another terminal with the same token exported (the loop needs `jq`):

```bash
id=$(curl -s -X POST http://127.0.0.1:8000/jobs \
  --oauth2-bearer "$CAMOUFOX_REST_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"url":"https://example.com","operation":"content"}' | jq -r .id)
while status=$(curl -s --oauth2-bearer "$CAMOUFOX_REST_TOKEN" \
  "http://127.0.0.1:8000/jobs/$id" | jq -r .status); do
  case "$status" in succeeded|failed) break;; esac
  sleep 0.2
done
curl -s --oauth2-bearer "$CAMOUFOX_REST_TOKEN" \
  "http://127.0.0.1:8000/jobs/$id/result"
```

| Endpoint | Returns |
|---|---|
| `POST /jobs` | `202` and the queued job |
| `GET /jobs/{id}` | The job's status: `queued`, `running`, `succeeded` or `failed` |
| `GET /jobs/{id}/result` | The result, or `409` with the job's error until it has succeeded |
| `GET /openapi.json` | The OpenAPI description, including every job field |
| `GET /docs` | That description rendered by Swagger UI |
| `GET /` | The web page |

Jobs support `content` (HTML or rendered text, with hyperlinks formatted as
Markdown in text mode) and `screenshot`, with optional selectors, navigation
waits, click and typing actions, timeouts, and per-job identity settings (`os`,
`timezone_id`, `geolocation`, and, with `--allow-private-networks`, `proxy`).

For a comment page, `actions` can expand collapsed replies and load further
replies before extracting content. This example describes a hypothetical page;
the selectors and completion conditions must match the actual site:

```json
{
  "url": "https://example.com/comments",
  "operation": "content",
  "format": "text",
  "wait_for": "#comments",
  "actions": [
    {
      "type": "click",
      "selector": "button.reply-toggle[aria-expanded='false']",
      "repeat": "until_absent",
      "max_clicks": 100,
      "after": "expanded"
    },
    {
      "type": "click",
      "selector": "button.load-replies",
      "repeat": "until_absent",
      "max_clicks": 100,
      "after": "hidden",
      "wait_for": ".replies-loaded"
    }
  ]
}
```

`wait_for` at the job level waits for a visible element before clicking; the
existing `selector` still selects the result after clicking. Without `repeat`,
an action clicks once and waits for its target to appear. Repeated actions are
rescanned together, one visible control per action at a time, so one action
can reveal new controls for another. They stop when none match. Each requires
`max_clicks` (1-1000) and `after`: `expanded` waits for the clicked control's
`aria-expanded` to become `true` or for it to detach; `hidden` waits for it to
become hidden or detach. The clicked control must no longer match its visible
selector after completion; otherwise the job fails rather than clicking it
again. Reaching a click limit with matching controls remaining also fails.

For asynchronous loading, an action's optional `wait_for` is a Playwright
selector relative to the clicked control's parent. It must not be visible
before the click and must become visible after it; choose a per-expansion
completion marker, not a reply that was already present. A control's state
change alone does not guarantee its network-loaded replies have arrived.
The job timeout bounds all waits. A repeated action with no visible matches
finishes immediately, so use the job-level `wait_for` when controls load
later. Clicks can navigate or submit forms. This operates on the current page,
not separate tabs, and does not collect comments discarded by virtualization.

#### Typing and other form controls

Besides `click`, an action can enter text, choose dropdown options and tick
boxes, so a job can fill in a search box or a form before reading the result.
File uploads are not supported. Every action targets the first visible
element matching its `selector`, waits for it to be ready, and runs once, in
order:

| Action | Fields | Effect |
| --- | --- | --- |
| `fill` | `text` (0-4096 characters), optional `sensitive` | Replaces the field's value in one step; `""` clears it |
| `type` | `text` (0-4096 characters), optional `delay` (0-1000 ms), optional `sensitive` | Focuses the field and types each character as key events, after any existing value |
| `press` | `key`, such as `Enter`, `Tab`, `ArrowDown` or `Control+A` | Presses the key in the focused field |
| `select` | `options`, 1-100 strings, each matched by value or label | Chooses them in a `<select>`; more than one only for `<select multiple>` |
| `check` | none | Ticks a checkbox or chooses a radio button; does nothing if it already is |
| `uncheck` | none | Clears a checkbox; does nothing if it already is clear |

Use `fill` for plain inputs; use `type` when the page reacts to keystrokes,
such as autocomplete. `sensitive: true` leaves `text` out of the job's status,
as with a proxy password; the job's result never contains it.

```json
{
  "url": "https://example.com/search",
  "operation": "content",
  "format": "text",
  "actions": [
    {"type": "fill", "selector": "input[name=q]", "text": "camoufox"},
    {"type": "press", "selector": "input[name=q]", "key": "Enter"}
  ],
  "selector": "#results"
}
```

`repeat`, `max_clicks`, `after` and an action's `wait_for` apply to clicks
only. After a `press` or click that navigates, use the job-level `selector` to
wait for the new page's content.

### The web page

Open <http://127.0.0.1:8000/> in a browser, enter the token, and submit jobs
from a form; results, including screenshots, are shown on the page. The token
is kept in that tab's `sessionStorage` and is carried into `/docs`. The page
is served under a strict Content Security Policy that lets it reach only this
service.

### From Python

`RestService` is the same service as a context manager. A custom launcher must
accept the `firefox_user_prefs` and `proxy` keyword arguments and forward them
unchanged to a fresh `AsyncCamoufox` browser, `proxy` as its launch proxy. It
must not return an existing browser or persistent context. A launcher that
cannot accept them fails at startup:

```python
import os
from camoucat.async_api import AsyncCamoufox
from camoufox_rest import RestService

def launcher(*, firefox_user_prefs, proxy):
    return AsyncCamoufox(headless=True, geoip=False, firefox_user_prefs=firefox_user_prefs, proxy=proxy)

with RestService(launcher, token=os.environ["CAMOUFOX_REST_TOKEN"]) as service:
    input(f"Listening on {service.url}; press Enter to stop\n")
```

The launcher contract and gateway protect page egress on the shipped Camoufox;
they are not a sandbox for an arbitrary browser binary or a malicious launcher.

## Docker

The image installs this package from the lockfile and fetches the browser at
build time. The container binds to all interfaces, refuses to start without
`CAMOUFOX_REST_TOKEN`, and keeps public-only egress by default:

```bash
docker build -t camoufox-rest .
export CAMOUFOX_REST_TOKEN=$(openssl rand -hex 16)
docker run --rm --shm-size=1g -p 127.0.0.1:8000:8000 \
  -e CAMOUFOX_REST_TOKEN camoufox-rest --trusted-authority 127.0.0.1:8000
```

Arguments after the image name are passed to `camoufox-rest`. For a different
published port, configure that advertised authority instead, for example
`-p 127.0.0.1:9000:8000` with `--trusted-authority 127.0.0.1:9000`.

With Compose, which publishes port 8000 on all host interfaces:

```bash
export CAMOUFOX_REST_TOKEN=$(openssl rand -hex 16)
docker compose up -d
```

### Image and browser updates

`compose.yaml` runs the arm64 image that the `image` workflow publishes to
GHCR. Each `camoucat` release pins the browser build it was tested with, so
`uv.lock` decides which browser the image gets. Every day the workflow looks for
a new stable `camoucat`; when there is one, or when `main` changes, it runs the
unit and browser tests, publishes the image and commits its tag to
`compose.yaml`. A GitOps deployment, such as a Portainer Git stack, then pulls it.

## Security model

**The token.** Every API request needs `Authorization: Bearer <token>`. The
token authenticates callers, not the pages they load. `/`, `/docs` and
`/openapi.json` contain no job data and load without it.

**Public-only egress.** By default the shared browser's only route out is a
loopback SOCKS5 gateway, set as its launch proxy, which carries navigation,
redirects, subresources and `ws`/`wss` for every job. For every connection the
gateway resolves once, rejects the entire answer if any address is non-public,
and connects a socket to a validated numeric address without resolving again.
IPv4-mapped IPv6 addresses are checked as IPv4. The browser enables Firefox's
localhost proxying, clears proxy bypasses and disables WebRTC, HTTP/3 and
WebTransport, so page traffic cannot bypass the gateway over UDP. DNS
prefetching and speculative connections are also disabled. The URL check when
a job is submitted is only early input validation, not the security boundary.

The gateway exits from this host, as an unproxied browser would, so contexts
carry no proxy of their own and keep the identity Camoufox draws without one:
no exit-IP lookup runs, and the launch passes `geoip=False` unless
`--launch-options` sets `geoip`. Camoufox prints a `LeakWarning` at startup
recommending `geoip=True` for the proxy; that advice is for remote proxies.
Following it here would look up this host's own IP and change every job's
identity.

The gateway holds at most 32 connections per `--concurrency` slot, including
handshakes; excess connections are closed. DNS and connection attempts share a
10-second handshake deadline; after connection, 10 seconds without traffic in
either direction or a blocked write closes the relay. The gateway closes every
socket when the service stops.

**`--allow-private-networks`.** Use it only for trusted jobs. It removes the
gateway and deliberately lets the browser and per-job proxies reach loopback,
private networks and metadata endpoints, including through redirects and page
scripts. A per-job `proxy` is refused without it, because a remote proxy's DNS
and connections cannot be constrained by the local gateway. With it, a job's
proxy places that job's context at the proxy's exit: its WebRTC IP, timezone,
locale and geolocation follow the exit IP unless the job sets them.

**`--launch-options`** configures the shared browser and is available only to
the operator. Public-only mode rejects `proxy`, `from_options`,
`persistent_context` and nested `launch_options`, and enforces its required
Firefox preferences even if launch options try to override them.

**`--trusted-authority`.** Every request requires one `Host` naming the
configured bind host or the concrete local listener IP, with the listener's
port. For wildcard binds behind Docker port mappings or a reverse proxy,
configure each advertised `HOST:PORT` with `--trusted-authority`; wildcard
binds do not trust arbitrary hostnames. Browser `Origin`, when present, must
exactly equal `http://` plus `Host`. Forwarded authority headers and ambiguous
framing are rejected; a reverse proxy must enforce its own external
authentication.

**Requests and limits.** Submissions require `Content-Type: application/json`,
a single `Content-Length`, and at most 16 KiB of body data. `--max-jobs`
bounds retained job records; a finished job is evicted when space is needed.
`--max-result-bytes` defaults to 4 MiB per serialized JSON result, including
URL, title, escaped HTML/text and base64 PNG. Oversized results fail without
being retained; stored errors are capped at the smaller of 1 KiB and that
limit. Retained result bytes are bounded by `max_jobs * max_result_bytes`;
browser memory and transient result extraction are not covered by this bound.
`--max-requests` defaults to 16 request workers; excess connections are
closed. Headers, body reads and response writes have a 10-second absolute
connection deadline. The Python API additionally exposes `request_timeout` to
configure that deadline.

Run behind an independently enforced egress firewall or network namespace when
loading untrusted pages; browser contexts isolate storage, not the host's
network or process resources.

## Development

```bash
uv sync --extra test
uv run pytest
```

`pytest` runs the unit tests, which need no browser or network. The end-to-end
egress test needs a real browser:

```bash
uv run python -m camoucat fetch
uv run pytest -m integration
```
