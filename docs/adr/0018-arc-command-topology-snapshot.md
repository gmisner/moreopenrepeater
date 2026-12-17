# ADR 0018 companion amendment — ARC Command topology snapshots

Status **draft for review**. GearBox approved the topology direction on 2026-12-16.
This amendment records the proposed wire revision and implementation requirements.
It follows [ADR 0018](0018-arc-command-handset-hub-protocol.md) and
[ADR 0019](0019-arc-command-authentication-and-network-profiles.md) under
[#521](https://github.com/gmisner/moreopenrepeater/issues/521) and the
[#221](https://github.com/gmisner/moreopenrepeater/issues/221) contracts stage.
It follows the topology UI [#536](https://github.com/gmisner/moreopenrepeater/issues/536)
and its handset-side authorization and export fixes
[#563](https://github.com/gmisner/moreopenrepeater/issues/563).

## Context

The ARC Command Hub already supplies directory and presence data to handsets.
Link adjacency and published fixed site coordinates need explicit authorization,
freshness, and removal semantics. `ArcHubTopologyTelemetry` remains a lab fixture
until a separate contract and conformance change lands. The order is amendment,
schema and fixtures, then Hub and SDK integration.

## Decision

Use an optional Hub-to-handset `topology.snapshot` on the authenticated WSS
session. Topology changes independently of directory subscriptions. Full
replacement snapshots let the handset remove old links and coordinates without
maintaining a stream of patches and tombstones.

### Negotiation and compatibility

- Introduce the extension in product protocol **0.2** with capability
  `topology.snapshot.v1`. Use the common envelope with `header.schema_version = 1`.
  Keep the existing hello/welcome shapes and baseline v0.1 message kinds.
- The handset requests a minor version in `client.hello`. A Hub supporting that
  minor confirms it in `hub.welcome.protocol`. Only a session on 0.2 or later
  with the capability in `hub.welcome.capabilities` may receive snapshots.
  Advertise the capability only for an authenticated session eligible for
  topology under the Hub's read policy. A later capability withdrawal requires
  clearing the view and renegotiating on a new session.
- A 0.1 client continues on 0.1 with directory and presence. A 0.2 client may
  retry 0.1 after an explicit `protocol.incompatible` response, on a fresh
  authenticated connection to the same verified Hub. Auth and TLS failures end
  the attempt. A session without the capability renders directory and presence
  data only.

### Authorization and publication

- The Hub computes effective site read access from the authenticated principal,
  `directory.read`, and the Hub's site visibility policy. An absent, unresolved,
  or empty site authorization yields an empty view. Both endpoints of every
  link must be visible. ADR 0019's PTT claims grant no topology visibility.
- The site operator must opt in per fixed site and choose the published precision.
  The Hub uses only that configured coordinate for an authorized site. Withhold
  coordinates by default. Reject non-finite or out-of-range coordinates. Omit
  operator, handset, and speaker location, raw peer identities, network
  endpoints, and coordinates for unpublished sites.
- Apply the effective read policy before serialization. Fence pending snapshots
  to the authenticated session and current permissions. On a partial scope
  change, discard queued older views and send a reduced or empty replacement.
  On authorization loss, follow ADR 0019 teardown. The handset also filters by
  its authorized directory and clears topology on disconnect, logout, session
  replacement, Hub switch, expiry, or capability loss. Keep snapshot data in
  session memory and omit graph details and coordinates from routine logs and
  diagnostic exports.

### Snapshot semantics

| Field | Requirement |
| --- | --- |
| `header` | Standard Hub message header. Use its `boot_id` and `seq` to reject older or duplicate snapshots within the current WSS session. `emitted_at` is diagnostic context. |
| `peer_links` | Logical link rows with a Hub-scoped opaque `link_id`, `local_site_id`, `remote_site_id`, `kind` (`peer` or `bridge`), and display `state` from the existing channel state enum. Resolve labels from the authorized directory. |
| `published_coordinates` | At most one entry per authorized, opted-in site. Each entry carries `site_id`, `latitude`, and `longitude` at the published precision. |
| `valid_for_ms` | Positive integer display lifetime, at most 15,000 ms. Start a monotonic timer on receipt and clear the view at expiry. This lifetime bounds handset retention and is separate from the age of observations at the Hub. |

Each snapshot replaces both lists, including when either is empty. Bind the
view to the authenticated connection and Hub boot ID. Discard frames from
prior connections or superseded authorization. On a new connection, start with
an empty view even if Hub session affinity is reused. Derive link state from
valid current-session site observations aged on the Hub's monotonic clock.
Repeated snapshots cannot make an old observation current. Display state is
informational and grants no transmit eligibility.

Send an initial view after the session has its effective read permissions.
Refresh on changes and periodically before expiry while topology is available.
Coalesce ordinary updates into one pending replacement per session. Prioritize
scope reductions and defer ordinary topology sends while session or TX control
is pending. Drop obsolete work before it enters the transport queue. The handset
clears expired data even when a replacement cannot be delivered. Use the existing
64-site limit, with up to 64 coordinates, 256 logical links, and 64 KiB of
serialized JSON per snapshot. If the authorized view exceeds a bound, send an
empty view and record a redacted diagnostic. Keep assembly, authorization lookups,
and serialization in the Hub sidecar.

### Conformance before real Hub integration

- Verify mixed-version handshake behavior in both directions, capability
  absence, and fallback after explicit incompatibility.
- Verify that the Hub omits hidden sites and links with a hidden endpoint
  before serialization. Cover operators with different views, absent scope,
  unpublished and invalid coordinates, and oversized views. Verify that
  ordinary diagnostic exports omit the graph and location data.
- Verify full replacement and expiry, late or duplicate updates, permission
  narrowing, queued sends, and reconnect or Hub switch. Confirm a v0.1 or
  unnegotiated session receives zero topology messages.
- Exercise the proposed limits with a slow client and measure the effect of an
  in-flight snapshot on signaling and lease traffic. Reduce the limits or cadence
  if needed to meet ADR 0018 timing requirements. Record the schema, golden
  fixtures, independent Hub and SDK decoding results, and any remaining production
  gates.
