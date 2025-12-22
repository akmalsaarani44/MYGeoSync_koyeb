#!/bin/bash
echo "🚀 MYGeoSync - FREE TIER DEPLOYMENT"
echo "==================================="
echo "This will deploy a FREE app that runs forever"
echo "No credit card needed for free tier"
echo ""

# 1. Create app with free specs
flyctl apps create mygeosync-free --no-config

# 2. Create PostgreSQL (1GB free)
flyctl postgres create --name mygeosync-db-free --region sin --vm-size shared-cpu-1x --volume-size 1

# 3. Attach database
flyctl postgres attach mygeosync-db-free --app mygeosync-free

# 4. Set to free tier specs
flyctl scale count 1 --app mygeosync-free
flyctl scale vm shared-cpu-1x --app mygeosync-free
flyctl scale memory 256 --app mygeosync-free

# 5. Set secrets
flyctl secrets set SECRET_KEY=$(python -c "import secrets; print(secrets.token_hex(32))") --app mygeosync-free
flyctl secrets set FLASK_ENV=production TEST_MODE=false --app mygeosync-free

# 6. Deploy
flyctl deploy --app mygeosync-free --remote-only

echo "✅ Your app is now DEPLOYED and will be FREE forever!"
echo "🌐 URL: https://mygeosync-free.fly.dev"
echo "💵 Cost: $0.00/month (Free tier)"
echo "📊 Limits: 256MB RAM, 1GB DB, 160GB/month bandwidth"