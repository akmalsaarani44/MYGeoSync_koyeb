import os
import secrets
from flask import Flask, render_template_string, request, redirect, url_for, flash, send_file
from flask_sqlalchemy import SQLAlchemy
from flask_bcrypt import Bcrypt
from flask_login import LoginManager, UserMixin, login_user, login_required, logout_user, current_user
from datetime import datetime, timedelta
import zipfile
import json
import io
import csv
import tempfile

app = Flask(__name__)

# Koyeb configuration
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'koyeb-mygeosync-secret-2024')
app.config['SQLALCHEMY_DATABASE_URI'] = os.environ.get('DATABASE_URL', 'sqlite:///mygeosync.db').replace('postgres://', 'postgresql://', 1)
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['SQLALCHEMY_ENGINE_OPTIONS'] = {
    'pool_recycle': 300,
    'pool_pre_ping': True,
}

db = SQLAlchemy(app)
bcrypt = Bcrypt(app)

login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login'
login_manager.login_message_category = 'info'

# Database Models
class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(100), unique=True, nullable=False)
    password_hash = db.Column(db.String(200), nullable=False)
    company_name = db.Column(db.String(100), default='MYGeoSync')
    full_name = db.Column(db.String(100))
    subscription_type = db.Column(db.String(20), default='trial')
    registration_date = db.Column(db.DateTime, default=datetime.utcnow)
    subscription_expiry = db.Column(db.DateTime, default=lambda: datetime.utcnow() + timedelta(days=30))
    is_active = db.Column(db.Boolean, default=True)
    is_admin = db.Column(db.Boolean, default=False)

class ConversionRecord(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    filename = db.Column(db.String(200))
    points_converted = db.Column(db.Integer)
    conversion_date = db.Column(db.DateTime, default=datetime.utcnow)
    file_size = db.Column(db.Integer)

# Initialize database
with app.app_context():
    db.create_all()
    if not User.query.filter_by(email='admin@mygeosync.com').first():
        admin = User(
            email='admin@mygeosync.com',
            company_name='MYGeoSync',
            full_name='Administrator',
            subscription_type='enterprise',
            subscription_expiry=datetime.utcnow() + timedelta(days=3650),
            is_admin=True
        )
        admin.password_hash = bcrypt.generate_password_hash('admin123').decode('utf-8')
        db.session.add(admin)
        db.session.commit()
        print("✅ Koyeb: Admin user created")

@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

# Conversion functions
def mrso_to_wgs84(x, y):
    lat = 5.0 + (y - 500000) / 110000
    lon = 101.0 + (x - 300000) / 111000
    return round(lat, 6), round(lon, 6)

def create_polygon_from_points(points_data):
    if len(points_data) < 3:
        return None
    sorted_points = sorted(points_data, key=lambda x: x['ID'])
    polygon_coords = [(p['Longitude'], p['Latitude']) for p in sorted_points]
    polygon_coords.append(polygon_coords[0])
    return polygon_coords

def create_kml_content(points_data, polygon_coords, base_name, line_color="ff0000ff", show_points=False, show_labels=False):
    points_kml = ""
    if show_points or show_labels:
        for point in points_data:
            label = f"<name>{point['Station']}</name>" if show_labels else ""
            if show_points:
                points_kml += f"""    <Placemark>
      {label}
      <Style><IconStyle><color>ff0000ff</color><scale>1.0</scale><Icon><href>http://maps.google.com/mapfiles/kml/paddle/red-circle.png</href></Icon></IconStyle><LabelStyle><scale>{1.0 if show_labels else 0}</scale></LabelStyle></Style>
      <Point><coordinates>{point['Longitude']},{point['Latitude']},0</coordinates></Point>
    </Placemark>
"""
            elif show_labels:
                points_kml += f"""    <Placemark>
      <name>{point['Station']}</name>
      <Style><IconStyle><scale>0</scale></IconStyle><LabelStyle><scale>1.0</scale></LabelStyle></Style>
      <Point><coordinates>{point['Longitude']},{point['Latitude']},0</coordinates></Point>
    </Placemark>
"""
    
    polygon_kml = ""
    if polygon_coords:
        coords_str = " ".join([f"{lon},{lat},0" for lon, lat in polygon_coords])
        polygon_kml = f"""    <Placemark>
      <name>{base_name}</name>
      <Style><LineStyle><color>{line_color}</color><width>2</width></LineStyle><PolyStyle><color>40000000</color><fill>1</fill></PolyStyle></Style>
      <Polygon><outerBoundaryIs><LinearRing><coordinates>{coords_str}</coordinates></LinearRing></outerBoundaryIs></Polygon>
    </Placemark>
"""
    
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<kml xmlns="http://www.opengis.net/kml/2.2">
<Document><name>{base_name}</name>{polygon_kml}{points_kml}</Document></kml>"""

def create_geojson_content(points_data, polygon_coords):
    features = []
    if polygon_coords:
        features.append({
            "type": "Feature",
            "properties": {"name": "Boundary", "type": "polygon"},
            "geometry": {"type": "Polygon", "coordinates": [polygon_coords]}
        })
    for point in points_data:
        features.append({
            "type": "Feature",
            "properties": {
                "ID": point['ID'], 
                "Station": point['Station'], 
                "Xcoord": point['Xcoord'], 
                "Ycoord": point['Ycoord'], 
                "type": "point"
            },
            "geometry": {
                "type": "Point", 
                "coordinates": [point['Longitude'], point['Latitude']]
            }
        })
    return {"type": "FeatureCollection", "features": features}

# Routes
@app.route('/')
def home():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard'))
    return redirect(url_for('login'))

@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard'))
    
    if request.method == 'POST':
        email = request.form.get('email')
        password = request.form.get('password')
        user = User.query.filter_by(email=email).first()
        
        if user and bcrypt.check_password_hash(user.password_hash, password):
            if not user.is_active:
                flash('Account is deactivated. Please contact support.', 'error')
                return redirect(url_for('login'))
            
            login_user(user)
            flash(f'Welcome to MYGeoSync, {user.full_name}!', 'success')
            return redirect(url_for('dashboard'))
        else:
            flash('Invalid email or password', 'error')
    
    return render_template_string('''
    <!DOCTYPE html>
    <html>
    <head>
        <title>Login - MYGeoSync</title>
        <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.1.3/dist/css/bootstrap.min.css" rel="stylesheet">
        <style>
            body { background: linear-gradient(135deg, #667eea 0%, #764ba2 100%); min-height: 100vh; padding: 20px; }
            .card { border: none; border-radius: 15px; box-shadow: 0 10px 30px rgba(0,0,0,0.2); }
        </style>
    </head>
    <body>
        <div class="container">
            <div class="row justify-content-center">
                <div class="col-md-5">
                    <div class="card">
                        <div class="card-header bg-primary text-white text-center py-4">
                            <h3><i class="fas fa-sign-in-alt me-2"></i>MYGeoSync Login</h3>
                            <p class="mb-0">Koyeb Deployment</p>
                        </div>
                        <div class="card-body p-4">
                            {% with messages = get_flashed_messages(with_categories=true) %}
                                {% if messages %}
                                    {% for category, message in messages %}
                                        <div class="alert alert-{{ 'danger' if category == 'error' else 'success' }}">{{ message }}</div>
                                    {% endfor %}
                                {% endif %}
                            {% endwith %}
                            <form method="POST">
                                <div class="mb-3">
                                    <label class="form-label">Email</label>
                                    <input type="email" class="form-control" name="email" required>
                                </div>
                                <div class="mb-3">
                                    <label class="form-label">Password</label>
                                    <input type="password" class="form-control" name="password" required>
                                </div>
                                <button type="submit" class="btn btn-primary w-100 py-2">Login</button>
                            </form>
                            <div class="text-center mt-3">
                                <a href="{{ url_for('register') }}">Don't have an account? Register</a>
                            </div>
                            <div class="text-center mt-3">
                                <small class="text-muted">Admin: admin@mygeosync.com / admin123</small>
                            </div>
                        </div>
                    </div>
                </div>
            </div>
        </div>
    </body>
    </html>
    ''')

@app.route('/register', methods=['GET', 'POST'])
def register():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard'))
    
    if request.method == 'POST':
        email = request.form.get('email')
        password = request.form.get('password')
        confirm_password = request.form.get('confirm_password')
        company_name = request.form.get('company_name', 'MYGeoSync')
        full_name = request.form.get('full_name')
        
        if password != confirm_password:
            flash('Passwords do not match', 'error')
            return redirect(url_for('register'))
        
        if User.query.filter_by(email=email).first():
            flash('Email already registered', 'error')
            return redirect(url_for('register'))
        
        user = User(
            email=email,
            company_name=company_name,
            full_name=full_name
        )
        user.password_hash = bcrypt.generate_password_hash(password).decode('utf-8')
        
        db.session.add(user)
        db.session.commit()
        
        flash('Registration successful! Please login.', 'success')
        return redirect(url_for('login'))
    
    return render_template_string('''
    <!DOCTYPE html>
    <html>
    <head>
        <title>Register - MYGeoSync</title>
        <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.1.3/dist/css/bootstrap.min.css" rel="stylesheet">
    </head>
    <body>
        <div class="container">
            <div class="row justify-content-center">
                <div class="col-md-6">
                    <div class="card">
                        <div class="card-header bg-success text-white text-center py-4">
                            <h3>Create MYGeoSync Account</h3>
                            <p class="mb-0">Koyeb Deployment</p>
                        </div>
                        <div class="card-body p-4">
                            <form method="POST">
                                <div class="mb-3">
                                    <label class="form-label">Full Name</label>
                                    <input type="text" class="form-control" name="full_name" required>
                                </div>
                                <div class="mb-3">
                                    <label class="form-label">Company Name</label>
                                    <input type="text" class="form-control" name="company_name" value="MYGeoSync" required>
                                </div>
                                <div class="mb-3">
                                    <label class="form-label">Email</label>
                                    <input type="email" class="form-control" name="email" required>
                                </div>
                                <div class="mb-3">
                                    <label class="form-label">Password</label>
                                    <input type="password" class="form-control" name="password" required>
                                </div>
                                <div class="mb-3">
                                    <label class="form-label">Confirm Password</label>
                                    <input type="password" class="form-control" name="confirm_password" required>
                                </div>
                                <button type="submit" class="btn btn-success w-100">Register</button>
                            </form>
                        </div>
                    </div>
                </div>
            </div>
        </div>
    </body>
    </html>
    ''')

@app.route('/dashboard')
@login_required
def dashboard():
    recent_conversions = ConversionRecord.query.filter_by(user_id=current_user.id)\
        .order_by(ConversionRecord.conversion_date.desc())\
        .limit(5).all()
    
    days_remaining = (current_user.subscription_expiry - datetime.utcnow()).days
    days_remaining = max(0, days_remaining)
    
    total_conversions = ConversionRecord.query.filter_by(user_id=current_user.id).count()
    total_points = db.session.query(db.func.sum(ConversionRecord.points_converted))\
        .filter(ConversionRecord.user_id == current_user.id).scalar() or 0
    
    return render_template_string('''
    <!DOCTYPE html>
    <html>
    <head>
        <title>Dashboard - MYGeoSync</title>
        <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.1.3/dist/css/bootstrap.min.css" rel="stylesheet">
    </head>
    <body>
        <nav class="navbar navbar-expand-lg navbar-dark bg-primary">
            <div class="container">
                <a class="navbar-brand" href="/dashboard">MYGeoSync - Koyeb</a>
                <div class="navbar-nav ms-auto">
                    <span class="navbar-text me-3">{{ current_user.email }}</span>
                    <a class="nav-link" href="{{ url_for('converter') }}">Converter</a>
                    <a class="nav-link" href="{{ url_for('account') }}">Account</a>
                    <a class="nav-link" href="{{ url_for('logout') }}">Logout</a>
                </div>
            </div>
        </nav>
        
        <div class="container mt-4">
            <h2>Dashboard</h2>
            <div class="row">
                <div class="col-md-3">
                    <div class="card text-white bg-primary mb-3">
                        <div class="card-body">
                            <h5>{{ days_remaining }}</h5>
                            <p>Days Remaining</p>
                        </div>
                    </div>
                </div>
                <div class="col-md-3">
                    <div class="card text-white bg-success mb-3">
                        <div class="card-body">
                            <h5>{{ total_conversions }}</h5>
                            <p>Total Conversions</p>
                        </div>
                    </div>
                </div>
                <div class="col-md-3">
                    <div class="card text-white bg-info mb-3">
                        <div class="card-body">
                            <h5>{{ total_points }}</h5>
                            <p>Points Converted</p>
                        </div>
                    </div>
                </div>
            </div>
            
            <a href="{{ url_for('converter') }}" class="btn btn-success btn-lg">Convert Coordinates</a>
            
            {% if recent_conversions %}
            <div class="mt-4">
                <h4>Recent Conversions</h4>
                <table class="table">
                    <thead>
                        <tr>
                            <th>File</th>
                            <th>Points</th>
                            <th>Date</th>
                        </tr>
                    </thead>
                    <tbody>
                        {% for conv in recent_conversions %}
                        <tr>
                            <td>{{ conv.filename }}</td>
                            <td>{{ conv.points_converted }}</td>
                            <td>{{ conv.conversion_date.strftime('%Y-%m-%d') }}</td>
                        </tr>
                        {% endfor %}
                    </tbody>
                </table>
            </div>
            {% endif %}
        </div>
    </body>
    </html>
    ''', recent_conversions=recent_conversions, days_remaining=days_remaining,
         total_conversions=total_conversions, total_points=total_points)

@app.route('/converter')
@login_required
def converter():
    return render_template_string('''
    <!DOCTYPE html>
    <html>
    <head>
        <title>Converter - MYGeoSync</title>
        <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.1.3/dist/css/bootstrap.min.css" rel="stylesheet">
    </head>
    <body>
        <nav class="navbar navbar-dark bg-primary">
            <div class="container">
                <a class="navbar-brand" href="/dashboard">MYGeoSync - Koyeb</a>
            </div>
        </nav>
        <div class="container mt-4">
            <h2>Coordinate Converter</h2>
            <form method="POST" action="/convert" enctype="multipart/form-data">
                <div class="mb-3">
                    <label class="form-label">Select CSV File</label>
                    <input type="file" class="form-control" name="file" accept=".csv" required>
                </div>
                <div class="mb-3">
                    <label class="form-label">KML Options</label>
                    <div class="form-check">
                        <input class="form-check-input" type="checkbox" name="show_points" value="true">
                        <label class="form-check-label">Show Points</label>
                    </div>
                    <div class="form-check">
                        <input class="form-check-input" type="checkbox" name="show_labels" value="true">
                        <label class="form-check-label">Show Labels</label>
                    </div>
                </div>
                <button type="submit" class="btn btn-primary">Convert</button>
            </form>
        </div>
    </body>
    </html>
    ''')

@app.route('/convert', methods=['POST'])
@login_required
def convert():
    try:
        if 'file' not in request.files:
            flash('No file uploaded', 'error')
            return redirect(url_for('converter'))
        
        file = request.files['file']
        if file.filename == '':
            flash('No file selected', 'error')
            return redirect(url_for('converter'))

        show_points = request.form.get('show_points') == 'true'
        show_labels = request.form.get('show_labels') == 'true'

        # Process CSV file
        points_data = []
        content = file.read().decode('utf-8-sig').splitlines()
        csv_reader = csv.reader(content)
        headers = [h.strip().replace('\ufeff', '').replace(' ', '').upper() for h in next(csv_reader)]
        
        # Simple column mapping
        col_mapping = {}
        for i, header in enumerate(headers):
            if 'ID' in header:
                col_mapping['ID'] = i
            elif 'STATION' in header:
                col_mapping['STATION'] = i
            elif 'X' in header:
                col_mapping['X'] = i
            elif 'Y' in header:
                col_mapping['Y'] = i
        
        # Process data
        for row in csv_reader:
            if len(row) < max(col_mapping.values()) + 1:
                continue
                
            try:
                point_id = int(row[col_mapping['ID']])
                station = str(row[col_mapping['STATION']])
                x_coord = float(row[col_mapping['X']])
                y_coord = float(row[col_mapping['Y']])
                
                lat, lon = mrso_to_wgs84(x_coord, y_coord)
                
                points_data.append({
                    'ID': point_id,
                    'Station': station,
                    'Xcoord': x_coord,
                    'Ycoord': y_coord,
                    'Latitude': lat,
                    'Longitude': lon
                })
            except (ValueError, IndexError):
                continue

        if not points_data:
            flash('No valid coordinates found', 'error')
            return redirect(url_for('converter'))

        # Create output files
        zip_buffer = io.BytesIO()
        base_name = file.filename.rsplit('.', 1)[0]
        
        with zipfile.ZipFile(zip_buffer, 'w', zipfile.ZIP_DEFLATED) as zip_file:
            # CSV output
            csv_buffer = io.StringIO()
            csv_writer = csv.writer(csv_buffer)
            csv_writer.writerow(['ID', 'Station', 'Xcoord', 'Ycoord', 'Latitude', 'Longitude'])
            for point in points_data:
                csv_writer.writerow([point['ID'], point['Station'], point['Xcoord'], 
                                   point['Ycoord'], point['Latitude'], point['Longitude']])
            zip_file.writestr(f'{base_name}_converted.csv', csv_buffer.getvalue())
            
            # KML output
            polygon_coords = create_polygon_from_points(points_data)
            kml_content = create_kml_content(points_data, polygon_coords, base_name, show_points=show_points, show_labels=show_labels)
            zip_file.writestr(f'{base_name}_boundary.kml', kml_content)
            
            # GeoJSON output
            geojson_content = create_geojson_content(points_data, polygon_coords)
            zip_file.writestr(f'{base_name}_boundary.geojson', json.dumps(geojson_content, indent=2))

        # Record conversion
        conversion_record = ConversionRecord(
            user_id=current_user.id,
            filename=file.filename,
            points_converted=len(points_data),
            file_size=len(content)
        )
        db.session.add(conversion_record)
        db.session.commit()
        
        zip_buffer.seek(0)
        flash(f'Successfully converted {len(points_data)} coordinates!', 'success')
        
        return send_file(
            zip_buffer,
            as_attachment=True,
            download_name=f'{base_name}_converted.zip',
            mimetype='application/zip'
        )
    
    except Exception as e:
        flash(f'Error: {str(e)}', 'error')
        return redirect(url_for('converter'))

@app.route('/account')
@login_required
def account():
    return render_template_string('''
    <!DOCTYPE html>
    <html>
    <head>
        <title>Account - MYGeoSync</title>
        <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.1.3/dist/css/bootstrap.min.css" rel="stylesheet">
    </head>
    <body>
        <nav class="navbar navbar-dark bg-primary">
            <div class="container">
                <a class="navbar-brand" href="/dashboard">MYGeoSync - Koyeb</a>
            </div>
        </nav>
        <div class="container mt-4">
            <h2>Account Settings</h2>
            <div class="card">
                <div class="card-body">
                    <p><strong>Email:</strong> {{ current_user.email }}</p>
                    <p><strong>Name:</strong> {{ current_user.full_name }}</p>
                    <p><strong>Company:</strong> {{ current_user.company_name }}</p>
                    <p><strong>Member Since:</strong> {{ current_user.registration_date.strftime('%Y-%m-%d') }}</p>
                    <p><strong>Subscription Expires:</strong> {{ current_user.subscription_expiry.strftime('%Y-%m-%d') }}</p>
                </div>
            </div>
        </div>
    </body>
    </html>
    ''')

@app.route('/logout')
@login_required
def logout():
    logout_user()
    flash('Logged out successfully', 'success')
    return redirect(url_for('login'))

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 8000))
    debug = os.environ.get('DEBUG', 'False').lower() == 'true'
    
    print("🚀 MYGeoSync - Koyeb Edition")
    print(f"📍 Port: {port}")
    print(f"🏢 Company: MYGeoSync")
    print(f"👤 Admin: admin@mygeosync.com / admin123")
    print(f"🌐 Platform: Koyeb")
    
    app.run(host='0.0.0.0', port=port, debug=debug)