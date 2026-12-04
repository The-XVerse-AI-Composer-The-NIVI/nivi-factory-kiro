# Silent SOME/IP drops between the Zenoh⇄SOME/IP bridge and S-CORE someipd

Source: `~/autoverse/ZENOH_SOMEIP_SCORE_MEMORY.md`, `cc_s-core/ZENOH_SOMEIP_BRIDGE_FIX.md` (verified end to end
2026-10-01). Each of these drops data **without an error log**. Check them first when "the event never arrives".

| # | Mismatch | Symptom | Fix (config only) |
|---|---|---|---|
| 1 | **Major version:** the bridge offers major 0 (DEFAULT_MAJOR), while someipd subscribes with `service_version_major` from its compiled config | subscription never matched; no log | set the S-CORE gateway json `service_version_major` to the peer's offer major (or set `major` in mapping.json) |
| 2 | **Eventgroup (Zenoh→SOME/IP direction):** someipd subscribes with eventgroup = event id (hardcoded), while the bridge offers all events in group 1 | `placeholder event` warning, `add_subscriber: Didnt insert client` | in mapping.json `zenoh_to_someip`, set `event_group` equal to `event_id` |
| 3 | **Payload type to Python consumers:** float32 on Zenoh, while vcu_zenoh `_parse_value` and CARLA `virtual_vehicle` do `float(payload.decode())` | value 2.0 sent, car coasts / wrong value | in `someip_to_zenoh` set `zenoh_type: "string"` (ASCII number) |
| 4 | **vsomeip.json port form:** the object form for `unreliable` | ILLEGAL_PORT | plain `"unreliable": 30500` |
| 5 | **Hex parsing:** a bare `1234` is read as 0x1234 | wrong service | write IDs as `"0x04D2"` strings or check the parser |

**Fingerprint of a working link** (bridge / someipd master log):
- `SUBSCRIBE(0100): [1234.0001.772X:ffff:0]` (major matches the offer);
- `OFFER(0101): [1234.0001:0.0]`;
- `SUBSCRIBE ACK(0101)` per eventgroup;
- no placeholder warnings.

**How to wire a new service:** take the IDs from the interface contract, then:
1. in the S-CORE gateway json, set the major to the peer's offer major and `eventgroup_ids` to the event ids;
2. in mapping.json, set `event_group = event_id` (Z2S) and `zenoh_type: "string"` toward Python consumers;
3. declare the service in vsomeip.json (plain port form);
4. add the S2Z `major` in mapping.json if the S-CORE side offers major 1 (service 0x0BB8 / 3000 and 0x0BBB / 3003 do).
