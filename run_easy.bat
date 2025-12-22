@echo off
echo 🚀 MYGeoSync Easy Setup
echo ========================
echo.

echo 📦 Installing requirements...
pip install Flask==2.3.3 Flask-SQLAlchemy==3.0.5 Flask-Bcrypt==1.0.1 Flask-Login==0.6.2 Flask-Mail==0.9.1

echo.
echo 🧪 Setting test mode...
set TEST_MODE=true

echo.
echo 🚀 Starting server...
echo 📍 Open: http://localhost:5000
echo 🔑 Admin: test-admin@mygeosync.com / testadmin123
echo 📝 Trial: 3 days
echo.
echo ⚠️  Press Ctrl+C to stop
echo.

python app_working.py
pause