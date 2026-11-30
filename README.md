# SwiftRecs

Personal recommendations for a [Remux](https://github.com/lostb1t/remux) server.

- Sign in with your existing Remux username and password. No separate accounts.
- Build a taste profile in a minute: languages, moods, and titles you loved or disliked.
- Watch history, favourites and watchlist are read from Remux for every user and keep the profile current.
- Recommendations come from the whole TMDB catalogue, not just your libraries.
- "Play on..." starts a title on any of your active Remux devices, even if it is in no library:
  SwiftRecs asks Remux to look the title up through its metadata addons and plays the result.

SwiftRecs never changes Remux catalogs, addons, collections or settings.

## Install on Unraid

1. Copy `unraid/swiftrecs.xml` to `/boot/config/plugins/dockerMan/templates-user/` on the server.
2. Docker tab, Add Container, choose the SwiftRecs template.
3. Fill in the Remux URL, a Remux admin API key and a free TMDB API key, then Apply.
4. Open `http://SERVER-IP:3233`.

## Run anywhere with Docker

```
docker run -d --name swiftrecs -p 3233:3233 -v /path/to/data:/data \
  -e REMUX_URL=http://remux:3020 -e REMUX_API_KEY=... -e TMDB_API_KEY=... \
  ghcr.io/daivikpatel9/swiftrecs:latest
```

## Optional: instant updates and rewatch tracking

History is read from Remux every 15 minutes. For immediate updates, add a webhook in the Remux
dashboard for the PlaybackStop and UserDataSaved events, sending all properties as JSON to
`http://SWIFTRECS-IP:3233/webhook/remux?secret=SECRET`. The secret is in the `webhook_secret`
file in the data folder.

## Development

```
pip install -r requirements.txt
cp .env.example .env   # fill in
python -m uvicorn app.main:app --port 3233
```

This product uses the TMDB API but is not endorsed or certified by TMDB.
