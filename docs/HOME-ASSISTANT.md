# SwiftRecs with Home Assistant

Home Assistant can see what a connected TV is playing and control it through SwiftRecs: switch it on, open the
app, play a title by name, pause, skip, change the volume. Nothing needs installing in Home Assistant; it uses
the built-in `rest` and `rest_command` integrations.

This works for TVs you have connected in SwiftRecs (Me, TVs). Home Assistant acts as the person who made the
access token, so it can use exactly the TVs that person has switched on.

## 1. Get what you need from SwiftRecs

1. Open SwiftRecs, go to **Me, TVs**, and connect your TV if you have not yet.
2. In the **Home Assistant** card, choose **Create token**. Copy it now: it is shown once.
3. Find the TV's id. Open `http://YOUR-SERVER:3233/api/tv` in the browser you are signed in with and note the
   `id` of the TV (12 letters and digits, for example `3fa9c1d2e4b7`).

Below, replace `YOUR-SERVER:3233` with the address you use for SwiftRecs, `TV_ID` with that id, and
`swr_YOUR_TOKEN` with the token.

## 2. Store the token

In Home Assistant's `secrets.yaml`:

```yaml
swiftrecs_auth: "Bearer swr_YOUR_TOKEN"
```

## 3. Show the TV and what it is playing

In `configuration.yaml`:

```yaml
rest:
  - resource: http://YOUR-SERVER:3233/api/tv/TV_ID/state
    headers:
      Authorization: !secret swiftrecs_auth
    scan_interval: 15
    timeout: 20
    sensor:
      - name: "Living room TV"
        unique_id: swiftrecs_living_room_tv
        value_template: "{{ value_json.state }}"
        json_attributes:
          - "on"
          - title
          - series
          - season
          - episode
          - position
          - duration
          - volume
          - muted
          - app
```

The sensor's state is one of `playing`, `paused`, `idle` (on, nothing playing), `off` or `unavailable`
(SwiftRecs could not reach the TV). `position` and `duration` are in seconds.

## 4. Control it

Still in `configuration.yaml`:

```yaml
rest_command:
  swiftrecs_tv:
    url: "http://YOUR-SERVER:3233/api/tv/{{ tv }}/command"
    method: post
    headers:
      Authorization: !secret swiftrecs_auth
    content_type: "application/json"
    payload: '{"command": "{{ command }}", "value": {{ value | default(0) }}}'
    timeout: 30

  swiftrecs_play:
    url: "http://YOUR-SERVER:3233/api/tv/{{ tv }}/play"
    method: post
    headers:
      Authorization: !secret swiftrecs_auth
    content_type: "application/json"
    payload: '{"title": {{ title | tojson }}}'
    timeout: 30

  swiftrecs_reopen:
    url: "http://YOUR-SERVER:3233/api/tv/{{ tv }}/reopen"
    method: post
    headers:
      Authorization: !secret swiftrecs_auth
    timeout: 30
```

Restart Home Assistant. You can now call these from automations, scripts and dashboard buttons:

```yaml
# Pause the living room TV
action: rest_command.swiftrecs_tv
data:
  tv: TV_ID
  command: pause

# Wake the TV, open the app and play something by name
action: rest_command.swiftrecs_play
data:
  tv: TV_ID
  title: "The Rookie"

# Put back what was last playing on the TV, a little before where it stopped
action: rest_command.swiftrecs_reopen
data:
  tv: TV_ID
```

Commands: `power`, `power_on`, `power_off`, `play_pause`, `play`, `pause`, `stop`, `next`, `previous`,
`forward` (30 seconds), `rewind` (10 seconds), `seek` (with `value` in seconds), `volume_up`, `volume_down`,
`mute`, `up`, `down`, `left`, `right`, `select`, `back`, `home`, `open_app`.

`swiftrecs_play` returns straight away and carries on in the background: from a TV that is off, expect 10 to 30
seconds before playback starts. For a series it starts the episode the token's owner is up to. To play an exact
title instead of the best match by name, send `{"type": "movie", "id": 603}` (or `"tv"`) with a TMDB id.

## 5. Optional: one media player card

This wraps the sensor and commands into a media player entity with power, play, pause, volume and skip buttons:

```yaml
media_player:
  - platform: universal
    name: Living room TV
    unique_id: swiftrecs_living_room_tv_player
    state_template: >
      {% set s = states('sensor.living_room_tv') %}
      {{ s if s in ['playing', 'paused', 'idle', 'off'] else 'unavailable' }}
    commands:
      turn_on:
        action: rest_command.swiftrecs_tv
        data: { tv: TV_ID, command: power_on }
      turn_off:
        action: rest_command.swiftrecs_tv
        data: { tv: TV_ID, command: power_off }
      media_play:
        action: rest_command.swiftrecs_tv
        data: { tv: TV_ID, command: play }
      media_pause:
        action: rest_command.swiftrecs_tv
        data: { tv: TV_ID, command: pause }
      media_play_pause:
        action: rest_command.swiftrecs_tv
        data: { tv: TV_ID, command: play_pause }
      media_stop:
        action: rest_command.swiftrecs_tv
        data: { tv: TV_ID, command: stop }
      media_next_track:
        action: rest_command.swiftrecs_tv
        data: { tv: TV_ID, command: next }
      media_previous_track:
        action: rest_command.swiftrecs_tv
        data: { tv: TV_ID, command: previous }
      volume_up:
        action: rest_command.swiftrecs_tv
        data: { tv: TV_ID, command: volume_up }
      volume_down:
        action: rest_command.swiftrecs_tv
        data: { tv: TV_ID, command: volume_down }
      volume_mute:
        action: rest_command.swiftrecs_tv
        data: { tv: TV_ID, command: mute }
```

The title that is playing stays on the sensor (`state_attr('sensor.living_room_tv', 'title')`); show it with an
entities or markdown card.

## Example automations

Dim the lights when something starts playing, and bring them back on pause:

```yaml
automation:
  - alias: "Movie lights"
    triggers:
      - trigger: state
        entity_id: sensor.living_room_tv
        to: "playing"
    actions:
      - action: light.turn_on
        target: { entity_id: light.living_room }
        data: { brightness_pct: 10 }

  - alias: "Pause when the doorbell rings"
    triggers:
      - trigger: state
        entity_id: binary_sensor.doorbell
        to: "on"
    conditions:
      - condition: state
        entity_id: sensor.living_room_tv
        state: "playing"
    actions:
      - action: rest_command.swiftrecs_tv
        data: { tv: TV_ID, command: pause }
```

## Good to know

- **Keep the token private.** Anyone with it can control the TVs its owner has switched on. It cannot sign in to
  SwiftRecs, read anyone's history or change settings. Delete it under Me, TVs to cut it off at once.
- **Stay signed in somewhere.** A token works while its owner is signed in to SwiftRecs on at least one browser
  or phone. If they sign out everywhere, sign in once and the token works again.
- **Several TVs:** repeat the `rest` block per TV with its own id and name. The two commands are shared; pass a
  different `tv`.
- **All TVs in one call:** `GET /api/tv/states` returns every switched-on TV; `GET /api/nowplaying` returns what
  is playing on any of the person's devices, connected TV or not.
- Older Home Assistant versions write `service:` where this page writes `action:`, and `trigger:`/`platform:`
  where it writes `triggers:`/`trigger:`.
