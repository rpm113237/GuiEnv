#!/bin/bash
# Virtual Environment Setup Script
# This creates or restores the Python virtual environment with all dependencies
# Usage: ./setup-venv.sh

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

echo "==============================================="
echo "GuiEnv Virtual Environment Setup"
echo "==============================================="

# Check if venv exists
if [ -d ".venv" ]; then
    echo "✓ Virtual environment already exists at .venv"
    echo "  Skipping creation..."
else
    echo "Creating virtual environment..."
    python3 -m venv .venv
    echo "✓ Virtual environment created"
fi

# Activate venv
echo "Activating virtual environment..."
source .venv/bin/activate

# Upgrade pip
echo "Upgrading pip..."
pip install --upgrade pip setuptools wheel

# Install requirements
if [ -f "requirements.txt" ]; then
    echo "Installing dependencies from requirements.txt..."
    pip install -r requirements.txt
    echo "✓ Dependencies installed"
else
    echo "⚠ requirements.txt not found!"
    echo "  Installing core dependencies..."
    pip install bleak==3.0.2 dbus-fast==5.2.0 pigpio==1.78 pyserial==3.5 pyserial-asyncio==0.6
fi

# Verify installation
echo ""
echo "==============================================="
echo "Verifying Installation"
echo "==============================================="
python3 -c "
import sys
print(f'Python: {sys.executable}')
print(f'Version: {sys.version.split()[0]}')
print()

packages = ['bleak', 'pigpio', 'serial', 'pyserial_asyncio', 'dbus_fast']
print('Checking packages:')
for pkg in packages:
    try:
        mod = __import__(pkg if pkg != 'serial' else 'serial', fromlist=[''])
        version = getattr(mod, '__version__', getattr(mod, 'VERSION', 'unknown'))
        print(f'  ✓ {pkg}: {version}')
    except ImportError as e:
        print(f'  ✗ {pkg}: NOT FOUND')
"

echo ""
echo "==============================================="
echo "✓ Setup Complete!"
echo "==============================================="
echo ""
echo "To use this environment, run:"
echo "  ./run.sh"
echo ""
echo "Or manually activate with:"
echo "  source .venv/bin/activate"
echo ""
