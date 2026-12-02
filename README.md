# badgecord

Spoof Discord's Game Time and Game Variety badges by sending telemetry that looks like real gameplay.

Old tools broke because Discord credits hours from 5-minute heartbeat slices, not one giant claim. This sends the right format.

## What it does

- Game Time badge: Claim hours from December 8, 2025 onward
- Game Variety badge: Track multiple unique games
- Auto-detects tokens from Discord or browser storage
- Shows your avatar and username so you know you're signed in
- Optional Windows executable fingerprint for extra authenticity

## Setup

```bash
python3 -m pip install -r requirements.txt
python3 main.py
```

Or use the launcher scripts:
- `./run.sh` on Linux or macOS
- `run.bat` on Windows

## Using it

1. Go to Settings and either scan for a token or paste one manually
2. Your profile shows up once the token is verified
3. Game Time tab: pick a game and how many hours to claim
4. Game Variety tab: pick how many unique games to track
5. Click start and wait for it to finish

Credentials stay in `~/.config/badgecord/config.json`. Nothing is sent anywhere except your token to Discord's API.

## Why 5-minute slices?

Discord's `/science` endpoint expects heartbeats every 5 minutes while a game is running. One big "I played 1000 hours" event doesn't work. This tool sends properly sequenced launch, heartbeat, and final_heartbeat events just like the real client does.

## Testing

```bash
python3 -m unittest discover -v tests/
```

All 9 tests should pass.
