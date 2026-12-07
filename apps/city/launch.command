#!/bin/bash

# NYC Today — Auto Launcher
# Double-click this file in Finder to start the app.

DIR="$(cd "$(dirname "$0")" && pwd)"

echo ""
echo "  🗺️  NYC Today"
echo "  ==================="
echo ""

# Check for Python 3
if ! command -v python3 &> /dev/null; then
    echo "  ❌ Python 3 not found."
    echo "  Install it with: brew install python"
    echo ""
    read -p "  Press Enter to close..."
    exit 1
fi

# Install / upgrade dependencies quietly
echo "  Checking dependencies..."
pip3 install flask flask-cors openai --quiet --break-system-packages 2>/dev/null \
  || pip3 install flask flask-cors openai --quiet 2>/dev/null

echo "  Starting server..."
echo "  Opening http://localhost:5050 in your browser..."
echo ""
echo "  Press Ctrl+C to stop."
echo ""

# Open the browser after a short delay so the server has time to start
(sleep 2 && open "http://localhost:5050") &

# Start the app
cd "$DIR" && python3 city.py
