# Security

SwiftRecs is meant to run on a private network next to your Remux server. It is not hardened for direct exposure to
the internet; put it behind a VPN such as Tailscale or an authenticating reverse proxy if you need remote access.

What it holds:

- The Remux API key and TMDB key entered on the setup screen, stored in the SQLite file in the data folder.
- A Remux access token for each signed-in user. Passwords are sent to Remux once at sign-in and are never stored.
- A shared secret for the optional webhook, in `webhook_secret` in the data folder.

Treat the data folder as sensitive and back it up like any other credential store.

## Reporting a problem

Please do not open a public issue for a security problem. Use GitHub's "Report a vulnerability" button on the
repository's Security tab so it can be fixed before it is disclosed.
