@echo off
echo 🎯 MYGeoSync Enhanced - 3-Day Trial with Security
echo =================================================
echo.

echo 📋 Setting enhanced environment...
set TEST_MODE=true
set FLASK_ENV=development
set SECRET_KEY=%RANDOM%%RANDOM%%RANDOM%%RANDOM%
set DATABASE_URL=sqlite:///mygeosync_enhanced.db

echo.
echo 🔐 Installing enhanced requirements...
pip install Flask-WTF==1.2.1 flask-limiter==3.3.0 psutil==5.9.8

echo.
echo 🚀 Starting Enhanced Version...
echo 📍 Open: http://localhost:5000
echo 📝 Trial: 3 DAYS ONLY
echo 🔐 Security: CSRF + Rate Limiting + Password Validation
echo 💰 Pricing: RM100/month or RM1,000/year
echo 🔑 Admin: test-admin@mygeosync.com / testadmin123
echo.

python app_enhanced.py
pause