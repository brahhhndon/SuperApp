#!/bin/bash

echo ""
echo " NYC Today - Neighborhood Events App"
echo " ========================================="
echo ""

# Check if Python 3 is available
if ! command -v python3 &> /dev/null; then
    echo " ERROR: Python 3 not found."
    echo " Install it with: brew install python"
    echo " Or download from: https://www.python.org/downloads/"
    exit 1
fi

# Create a virtual environment if one doesn't exist
if [ ! -d "venv" ]; then
    echo " Creating virtual environment..."
    python3 -m venv venv
fi

# Activate the virtual environment
source venv/bin/activate

# Install / upgrade dependencies
echo " Installing dependencies..."
pip install -r requirements.txt --quiet

echo ""
echo " Starting server..."
echo " Open your browser to: http://localhost:5050"
echo " Press Ctrl+C to stop"
echo ""

python city.py
