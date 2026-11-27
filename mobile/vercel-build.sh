#!/usr/bin/env bash
# Vercel build step for the Flutter web app. Vercel has no Flutter, so install it here.
set -euo pipefail
if [ ! -d flutter ]; then
  git clone https://github.com/flutter/flutter.git -b stable --depth 1
fi
export PATH="$PWD/flutter/bin:$PATH"
flutter config --no-analytics >/dev/null 2>&1 || true
flutter pub get
# API_URL = your Render backend, set in Vercel -> Project Settings -> Environment Variables
flutter build web --release --dart-define=API_URL="${API_URL:-https://office-tracker-app-u6j7.onrender.com}"
