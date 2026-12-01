# KMSdeco — Home Assistant custom integration

Reverse engineered from the **KMSdeco v2.9 Android app** and using **Android BTSnooping**.
>[KMS Deco (10 FUNCTIONS) SMART FLAGPOLE LIGHT](http://www.kmsdeco.com/10-functions-smart-flagpole-light_p0660.html)

Controls KMSdeco lights straight from the Bluetooth adapter of your
Home Assistant machine. No ESP32 needed.

The lights don't use a Bluetooth connection: the app broadcasts a specially crafted BLE advertisement that
the lights' 2.4 GHz receiver picks up. This integration sends exactly the same advertisements (verified
byte-for-byte against an Android HCI snoop log of the real app). The lights never report back, so the
states in Home Assistant are what was last sent, not what the lights report. The light is shown as a normal
toggle; if the lights get out of sync (remote or app used), just switch it again.

## What you get

| Entity | Function |
|---|---|
| `light.<name>` | on/off, brightness (4 steps in the controller), the 10 programmes as **effects** |
| `select.<name>_speed` | speed 1–4 |
| `select.<name>_timer` | off / 4 h / 6 h / 8 h / 6 h on 6 h off (3 h on 9 h off) |
| `button.<name>_pair_to_group_N` | pairing ("Device Setting" in the app), one per configured group |

Effects: Combination, In waves, Sequential, Slow glow, Chasing/flash, Slow fade, Twinkle/flash,
Steady on (A), Steady on (B), Steady on.

Commands are broadcast one after another for up to 1 s each; when another command is waiting the running
one is cut short after 300 ms.

## Installation

1. Copy `custom_components/kmsdeco` to `/config/custom_components/kmsdeco`
   (or add this folder as a custom repository in HACS, category *Integration*).
2. Restart Home Assistant.
3. *Settings → Devices & services → Add integration → KMSdeco* (search for "KMS").
4. Choose the name, the Bluetooth adapter (`hci0`, …) and the group(s). Lights are in group 1 unless you
   changed that in the app.

Options (gear icon on the integration): groups, broadcast duration per command (default 1000 ms) and
advertising interval (default 100 ms, same as the app; at 20 ms the plug only reacts to on/off when the
burst ends). Like the app, a newer command cuts the running one short after 300 ms, so quick clicks
don't wait in a queue.

## Logo

The Home Assistant frontend loads integration logos only from `brands.home-assistant.io`, where custom
integrations normally have no images. This integration therefore serves its own images from
`custom_components/kmsdeco/brand/` at `/kmsdeco_brand/…` and adds a tiny frontend module
(`kmsdeco-brand.js`) that rewrites the `brands.home-assistant.io/_/kmsdeco/…` image URLs to those local
copies. Nothing else is touched. After installing or updating, reload the browser once (Cmd/Ctrl+Shift+R).

## Requirements

- A **local** Bluetooth adapter on the Home Assistant machine. ESPHome Bluetooth proxies can't send
  advertisements; use the ESPHome component from the other package for that.
- Linux kernel 5.11 or newer (Home Assistant OS is fine). Older kernels still work, but at the adapter's
  default (slow) interval.
- Home Assistant must be allowed to use the Bluetooth management socket (`NET_ADMIN`) and run in the host
  network namespace. On **Home Assistant OS / Supervised** this is already the case. For **Docker**:
  `--network=host --cap-add=NET_ADMIN --cap-add=NET_RAW` (the same thing Home Assistant's own Bluetooth
  integration needs).

### Why not BlueZ's D-Bus advertising API?

The frame only works when the manufacturer data is the first and only AD structure in the advertisement.
BlueZ may insert a *Flags* structure in front of it, which breaks the whitening alignment. The integration
therefore talks to the kernel's Bluetooth management API (MGMT) directly: it adds an advertising
instance with advertising flags 0 (non-connectable, no Flags, no name), so the kernel sends the data
exactly as given. It only uses a free advertising instance and removes it after each command, so Home
Assistant's own Bluetooth (scanning, connections) keeps working.

## Troubleshooting

| Error during setup | Meaning |
|---|---|
| *not allowed to use the Bluetooth management interface* | missing `NET_ADMIN` (Docker without `--cap-add`) |
| *no Bluetooth support available* | no host networking, or no Bluetooth in the kernel/container |
| *adapter not found* / *switched off* | check `hci0` under Settings → System → Hardware, or `bluetoothctl show` |

Checking what goes on air: scan with nRF Connect on a phone. Advertising data should be exactly
`18 FF 71 0F 18 87 52 D7 …` (25 bytes) with **no** `02 01 …` (Flags) in front. Decode payloads with
`python3 kmsdeco.py decode <hex>` from the ESPHome package.

**Diagnostics:** on the device page choose ⋮ → *Download diagnostics*. It shows the adapter, the group
mask that is sent, how many commands went out, the last error and the result of the self-check: on the
first command after a (re)start the integration reads back, via the HCI monitor channel (like `btmon`),
exactly what the kernel handed to the Bluetooth controller. If the kernel put a Flags structure in front
of the KMSdeco data (happens when BR/EDR is disabled on the adapter), the integration moves it behind
the data automatically and logs a warning.

Debug logging (also runs the self-check on every command):

```yaml
logger:
  logs:
    custom_components.kmsdeco: debug
```

## Development

```bash
pip install pytest-homeassistant-custom-component
pytest
```

The tests cover: the encoder against all 26 distinct payloads captured from the app, the MGMT
packet layout against a fake kernel (including fallbacks), the config/options flow and the entities.
Not yet tested on real hardware.
