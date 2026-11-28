#!/bin/bash
# GuiEnv Application Launcher
# This script activates the virtual environment and runs the BLE GUI application
# Save this file as: run.sh
# Usage: ./run.sh

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

# Activate virtual environment
source .venv/bin/activate

# Verify required packages
echo "Checking dependencies..."
python3 -c "import bleak; import pigpio; import serial; print('✓ All dependencies found')"

# Run the application
echo "Starting BLE_plus_serial application..."
python3 BLE_plus_serial.py "$@"
