@echo off
echo 🔧 Fixing Python 3.14 compatibility issues...
echo.

echo 📦 Uninstalling existing packages...
pip uninstall -y Flask Flask-SQLAlchemy Flask-Bcrypt Flask-Login Flask-Mail pyproj

echo.
echo 📦 Installing compatible versions...
pip install "Flask<2.4"
pip install "Flask-SQLAlchemy<3.1"
pip install "Flask-Bcrypt<1.1"
pip install "Flask-Login<0.7"
pip install "Flask-Mail<1.0"
pip install "pyproj<4.0"

echo.
echo ✅ Done! Try running the app again.
pause