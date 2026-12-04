
# badgecord

Spoof Discord's Game Time and Game Variety badges by sending telemetry that looks like real gameplay.

Old tools broke because Discord credits hours from 5-minute heartbeat slices, not one giant claim. This sends the right format.
[![Watch the Badgecord setup tutorial](badgecord-thumbnail.png)](https://youtu.be/Ks-kA5eIiyI)
<div align="center">
  
![Python](https://img.shields.io/badge/Python-3.10%2B-blue?logo=python&logoColor=white)
![Platform](https://img.shields.io/badge/Platform-Linux%20%7C%20macOS%20%7C%20Windows-lightgrey)
![Tests](https://img.shields.io/badge/Tests-9%20passing-brightgreen)
![License](https://img.shields.io/github/license/frteddz/badge-cord)

</div>

> [!WARNING]
> **Use at your own risk.** Automating telemetry or using user tokens violates [Discord's Terms of Service](https://discord.com/terms) and can get your account **banned**. I take no responsibility for any action taken against your account.

## What it does

- Game Time badge: Claim hours from December 8, 2025 onward
- Game Variety badge: Track multiple unique games
- Auto-detects tokens from Discord or browser storage
- Shows your avatar and username so you know you're signed in
- Optional Windows executable fingerprint for extra authenticity

## Setup

### Prerequisites
- **Python 3.10+** installed and on your `PATH`
- **Git** (optional, if cloning the repository)

### 1. Clone or Download the Project
```bash
git clone [https://github.com/frteddz/badge-cord.git](https://github.com/frteddz/badge-cord.git)
cd badge-cord
```

### 2. Create a Virtual Environment & Install Dependencies
Set up a `.venv` environment and install dependencies from `requirements.txt`:

- **Linux / macOS (`bash` / `zsh`):**
  ```bash
  python3 -m venv .venv
  source .venv/bin/activate
  pip install -r requirements.txt
  ```
- **Linux / macOS (`fish`):**
  ```fish
  python3 -m venv .venv
  source .venv/bin/activate.fish
  pip install -r requirements.txt
  ```
- **Windows (PowerShell / Command Prompt):**
  ```powershell
  python -m venv .venv
  .venv\Scripts\activate
  pip install -r requirements.txt
  ```

### 3. Run the App
Use the launcher script for your OS:

- **Linux / macOS:**
  ```bash
  chmod +x run.sh
  ./run.sh
  ```
- **Windows:**
  ```cmd
  run.bat
  ```

*(If you already have `.venv` set up, you can also run `main.py` directly using `.venv/bin/python main.py` on Linux/macOS or `.venv\Scripts\python main.py` on Windows.)*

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
