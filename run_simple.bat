@echo off
echo 🎯 MYGeoSync - 3-Day Trial Only
echo ================================
echo.

echo 📋 Setting test mode...
set TEST_MODE=true

echo.
echo 🚀 Starting 3-Day Trial Version...
echo 📍 Open: http://localhost:5000
echo 📝 Trial: 3 DAYS ONLY (No 30-day option)
echo 💰 Pricing: RM100/month or RM1,000/year
echo 🔑 Admin: test-admin@mygeosync.com / testadmin123
echo.

python app_simple.py
pause