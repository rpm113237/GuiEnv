# GuiEnv - Virtual Environment Setup Guide

## The Problem You Had

You were running the app with system Python (`/usr/bin/python3`) instead of the virtual environment (`.venv`). This meant:
- Packages installed in `.venv` weren't visible
- Each new terminal window started fresh without the venv activated
- Pigpio appeared "installed" in some contexts but not others

## The Solution

We've created **three files** to fix this permanently:

### 1. **`run.sh`** ← THE MAGIC LINK YOU WERE LOOKING FOR 🎯

This is the **easy button**. Use it to run the app correctly every time:

```bash
./run.sh
```

What it does:
- ✓ Activates the `.venv` virtual environment
- ✓ Verifies all dependencies are installed
- ✓ Runs `BLE_plus_serial.py` with correct Python path
- ✓ Works the same in every new terminal window

**This is what you should use going forward!**

### 2. **`setup-venv.sh`** ← Run this if you ever need to restore the venv

If something happens to `.venv`:

```bash
./setup-venv.sh
```

What it does:
- ✓ Creates `.venv` if it doesn't exist
- ✓ Installs all packages from `requirements.txt`
- ✓ Verifies everything installed correctly
- ✓ Shows you the installation summary

### 3. **`requirements.txt`** ← Dependency manifest

Lists all Python packages needed:
- bleak (BLE library)
- pigpio (GPIO control)
- pyserial (Serial communication)
- pyserial-asyncio (Async serial)
- dbus-fast (DBus communication)

This file is used by `setup-venv.sh` and `pip install -r requirements.txt`.

---

## How to Use (Quick Start)

### Every Time You Want to Run the App:

```bash
cd /home/rpm/GuiEnv
./run.sh
```

That's it! No need to manually activate the venv.

### If Dependencies Change:

```bash
# Update requirements.txt with new packages
# Then run:
./setup-venv.sh
```

### If You Want to Work with the Venv Manually:

```bash
cd /home/rpm/GuiEnv
source .venv/bin/activate        # Activate venv
python3 BLE_plus_serial.py       # Run app
# ... do other Python work ...
deactivate                        # Exit venv when done
```

---

## Why This Works

### Before (Problem):
```
Terminal 1: $ python3 BLE_plus_serial.py
            ↓ Uses: /usr/bin/python3 (system Python)
            ✗ pigpio not found (not installed there)

Terminal 2: $ python3 BLE_plus_serial.py
            ↓ Uses: /usr/bin/python3 (system Python)
            ✗ pigpio not found again
```

### After (Solution):
```
Terminal 1: $ ./run.sh
            ↓ Activates .venv
            ↓ Uses: /home/rpm/GuiEnv/.venv/bin/python3
            ✓ pigpio found (installed in venv)

Terminal 2: $ ./run.sh
            ↓ Activates .venv
            ↓ Uses: /home/rpm/GuiEnv/.venv/bin/python3
            ✓ pigpio found (same venv, same packages)
```

---

## Verifying It Works

### Check Python path:
```bash
./run.sh 2>&1 | head -5
```

Should show:
```
Checking dependencies...
✓ All dependencies found
Starting BLE_plus_serial application...
```

### Verify pigpio manually:
```bash
source .venv/bin/activate
python3 -c "import pigpio; print('✓ pigpio found')"
deactivate
```

---

## Troubleshooting

### "pigpio not found" error:
```bash
./setup-venv.sh
```

This reinstalls all packages from `requirements.txt`.

### "run.sh: command not found":
```bash
chmod +x run.sh
./run.sh
```

### "Permission denied" on run.sh:
```bash
chmod +x run.sh
./run.sh
```

### ".venv broken or missing":
```bash
rm -rf .venv
./setup-venv.sh
./run.sh
```

This recreates the entire venv from scratch.

---

## Git Status

These files are not committed (they're created locally):
- `.venv/` ← Local virtual environment (not in git)
- `run.sh` ← Local launcher (you can commit this if you want)
- `setup-venv.sh` ← Local setup script (you can commit this if you want)
- `requirements.txt` ← **Should commit this!** (tracks dependencies)

To add to git:
```bash
git add requirements.txt run.sh setup-venv.sh
git commit -m "Add venv setup scripts and requirements"
```

---

## For VS Code Users

If you want VS Code to use the right Python:

1. Open VS Code in the GuiEnv folder
2. Press `Ctrl+Shift+P` → "Python: Select Interpreter"
3. Choose: `./venv/bin/python3`
4. Done!

Then when you run code, it will use the correct environment.

---

## Summary

**TL;DR:**
- 🎯 Use `./run.sh` to run the app (activates venv automatically)
- 📦 Use `./setup-venv.sh` if packages get messed up (reinstalls everything)
- 📄 `requirements.txt` tracks all dependencies (commit this to git)

**The magic link is: `./run.sh`** ✨

No more "pigpio not found" errors across different terminal windows!
