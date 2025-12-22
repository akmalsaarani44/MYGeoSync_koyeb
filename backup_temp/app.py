import os
import base64
import secrets
from flask import Flask, render_template, request, redirect, url_for, flash, session, jsonify, send_file
from flask import make_response
from flask_sqlalchemy import SQLAlchemy
from flask_bcrypt import Bcrypt
from flask_login import LoginManager, UserMixin, login_user, login_required, logout_user, current_user
from flask_mail import Mail, Message
from datetime import datetime, timedelta
import zipfile
import json
import io
import csv
import tempfile
import logging
from logging.handlers import RotatingFileHandler

# Initialize Flask app
app = Flask(__name__)

# Configuration for Render
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'mygeosync-pro-secret-key-2024')
app.config['SQLALCHEMY_DATABASE_URI'] = os.environ.get('DATABASE_URL', 'sqlite:///mygeosync.db').replace('postgres://', 'postgresql://', 1)
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['MAIL_SERVER'] = os.environ.get('MAIL_SERVER', 'smtp.gmail.com')
app.config['MAIL_PORT'] = int(os.environ.get('MAIL_PORT', 587))
app.config['MAIL_USE_TLS'] = True
app.config['MAIL_USERNAME'] = os.environ.get('MAIL_USERNAME', '')
app.config['MAIL_PASSWORD'] = os.environ.get('MAIL_PASSWORD', '')
app.config['MAIL_DEFAULT_SENDER'] = os.environ.get('MAIL_DEFAULT_SENDER', '')

# Initialize extensions
db = SQLAlchemy(app)
bcrypt = Bcrypt(app)
mail = Mail(app)

# Login manager
login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login'
login_manager.login_message_category = 'info'

# Try to import pyproj for better coordinate conversion
try:
    from pyproj import Transformer
    PYPROJ_AVAILABLE = True
    print("✅ pyproj is available - using exact coordinate transformation")
except ImportError:
    PYPROJ_AVAILABLE = False
    print("🔧 Using fast approximate conversion optimized for Malaysia")

# Enhanced Database Models with Payment Tracking
class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(100), unique=True, nullable=False)
    password_hash = db.Column(db.String(200), nullable=False)
    company_name = db.Column(db.String(100), default='MYGeoSync')
    full_name = db.Column(db.String(100))
    phone = db.Column(db.String(20))
    company_reg_no = db.Column(db.String(50))
    subscription_type = db.Column(db.String(20), default='trial')
    registration_date = db.Column(db.DateTime, default=datetime.utcnow)
    subscription_expiry = db.Column(db.DateTime, default=lambda: datetime.utcnow() + timedelta(days=30))
    is_active = db.Column(db.Boolean, default=True)
    is_admin = db.Column(db.Boolean, default=False)
    is_verified = db.Column(db.Boolean, default=False)
    
    # Payment Tracking Fields
    payment_status = db.Column(db.String(20), default='trial')  # 'trial', 'pending', 'paid', 'overdue'
    payment_method = db.Column(db.String(50), default='bank_transfer')  # 'bank_transfer', 'manual'
    last_payment_date = db.Column(db.DateTime)
    invoice_number = db.Column(db.String(50))
    
    # Relationships
    conversions = db.relationship('ConversionRecord', backref='user', lazy=True, cascade='all, delete-orphan')
    support_tickets = db.relationship('SupportTicket', backref='user', lazy=True)

class ConversionRecord(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    filename = db.Column(db.String(200))
    points_converted = db.Column(db.Integer)
    conversion_date = db.Column(db.DateTime, default=datetime.utcnow)
    file_size = db.Column(db.Integer)
    zip_filename = db.Column(db.String(200))  # Store the ZIP filename for re-download
    status = db.Column(db.String(20), default='completed')  # 'completed', 'failed'

class SupportTicket(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    subject = db.Column(db.String(200))
    message = db.Column(db.Text)
    status = db.Column(db.String(20), default='open')
    created_date = db.Column(db.DateTime, default=datetime.utcnow)
    admin_notes = db.Column(db.Text)

class SystemConfig(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    key = db.Column(db.String(100), unique=True, nullable=False)
    value = db.Column(db.Text)
    description = db.Column(db.String(255))

# Initialize database
with app.app_context():
    db.create_all()
    # Create admin user if not exists
    if not User.query.filter_by(email='admin@mygeosync.com').first():
        admin = User(
            email='admin@mygeosync.com',
            company_name='MYGeoSync',
            full_name='Administrator',
            phone='+60123456789',
            subscription_type='enterprise',
            subscription_expiry=datetime.utcnow() + timedelta(days=3650),
            is_admin=True,
            is_verified=True,
            payment_status='paid'
        )
        admin.password_hash = bcrypt.generate_password_hash('admin123').decode('utf-8')
        db.session.add(admin)
        db.session.commit()
        print("✅ Admin user created: admin@mygeosync.com / admin123")

@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

# Email sending function
def send_email(to, subject, body):
    """Send email using configured SMTP"""
    try:
        if not app.config['MAIL_USERNAME'] or not app.config['MAIL_PASSWORD']:
            print("⚠️ Email not configured - skipping send")
            return False
            
        msg = Message(
            subject=subject,
            recipients=[to],
            body=body,
            sender=app.config['MAIL_DEFAULT_SENDER']
        )
        mail.send(msg)
        print(f"✅ Email sent to {to}")
        return True
    except Exception as e:
        print(f"❌ Email error: {e}")
        return False

# Payment reminder system
def check_and_send_payment_reminders():
    """Check for expiring subscriptions and send reminders"""
    with app.app_context():
        users = User.query.filter(
            User.is_active == True,
            User.payment_status.in_(['trial', 'paid'])
        ).all()
        
        for user in users:
            days_remaining = (user.subscription_expiry - datetime.utcnow()).days
            if days_remaining in [7, 3, 1] and days_remaining > 0:
                subject = f"MYGeoSync Subscription Reminder - {days_remaining} Days Left"
                body = f"""
Dear {user.full_name},

Your MYGeoSync subscription will expire in {days_remaining} days.

Subscription Details:
- Expiry Date: {user.subscription_expiry.strftime('%Y-%m-%d')}
- Plan: {user.subscription_type.title()}
- Payment Status: {user.payment_status.title()}

To continue using MYGeoSync, please make payment via bank transfer.

After payment, email your receipt to {app.config['MAIL_USERNAME']} or reply to this email.

Thank you,
MYGeoSync Team
                """
                send_email(user.email, subject, body)

# Coordinate conversion functions
def mrso_to_wgs84(x, y):
    """Convert MRSO to WGS84 coordinates - uses exact transformation if pyproj available"""
    if PYPROJ_AVAILABLE:
        transformer = Transformer.from_crs("ESRI:102062", "EPSG:4326", always_xy=True)
        lon, lat = transformer.transform(x, y)
        return round(lat, 6), round(lon, 6)
    else:
        # Optimized approximation for Malaysia
        lat = 5.0 + (y - 500000) / 110000
        lon = 101.0 + (x - 300000) / 111000
        return round(lat, 6), round(lon, 6)

def create_polygon_from_points(points_data):
    """Create closed polygon from points"""
    if len(points_data) < 3:
        return None
    sorted_points = sorted(points_data, key=lambda x: x['ID'])
    polygon_coords = [(p['Longitude'], p['Latitude']) for p in sorted_points]
    polygon_coords.append(polygon_coords[0])
    return polygon_coords

def create_kml_content(points_data, polygon_coords, base_name, line_color="ff0000ff", show_points=False, show_labels=False):
    """Generate KML content for Google Earth"""
    points_kml = ""
    if show_points or show_labels:
        for point in points_data:
            label = f"<name>{point['Station']}</name>" if show_labels else ""
            
            if show_points:
                points_kml += f"""    <Placemark>
      {label}
      <Style>
        <IconStyle>
          <color>ff0000ff</color>
          <scale>1.0</scale>
          <Icon>
            <href>http://maps.google.com/mapfiles/kml/paddle/red-circle.png</href>
          </Icon>
        </IconStyle>
        <LabelStyle>
          <scale>{1.0 if show_labels else 0}</scale>
        </LabelStyle>
      </Style>
      <Point>
        <coordinates>{point['Longitude']},{point['Latitude']},0</coordinates>
      </Point>
    </Placemark>
"""
            elif show_labels:
                points_kml += f"""    <Placemark>
      <name>{point['Station']}</name>
      <Style>
        <IconStyle>
          <scale>0</scale>
        </IconStyle>
        <LabelStyle>
          <scale>1.0</scale>
        </LabelStyle>
      </Style>
      <Point>
        <coordinates>{point['Longitude']},{point['Latitude']},0</coordinates>
      </Point>
    </Placemark>
"""
    
    polygon_kml = ""
    if polygon_coords:
        coords_str = " ".join([f"{lon},{lat},0" for lon, lat in polygon_coords])
        polygon_kml = f"""    <Placemark>
      <name>{base_name}</name>
      <Style>
        <LineStyle>
          <color>{line_color}</color>
          <width>2</width>
        </LineStyle>
        <PolyStyle>
          <color>40000000</color>
          <fill>1</fill>
        </PolyStyle>
      </Style>
      <Polygon>
        <outerBoundaryIs>
          <LinearRing>
            <coordinates>{coords_str}</coordinates>
          </LinearRing>
        </outerBoundaryIs>
      </Polygon>
    </Placemark>
"""
    
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<kml xmlns="http://www.opengis.net/kml/2.2">
<Document>
  <name>{base_name}</name>
{polygon_kml}
{points_kml}
</Document>
</kml>"""

def create_geojson_content(points_data, polygon_coords, line_color="ff0000ff"):
    """Create GeoJSON content - Copernicus compatible (Polygon only, NO POINTS, NO FILL)"""
    features = []
    
    if polygon_coords:
        # Convert KML color (AABBGGRR) to HEX (RRGGBB)
        # Example: ff0000ff -> A=ff, BB=00, GG=00, RR=ff -> RR=ff, GG=00, BB=00 -> ff0000
        hex_color = f"#{line_color[6:8]}{line_color[4:6]}{line_color[2:4]}"
        
        features.append({
            "type": "Feature",
            "properties": {
                "name": "Boundary",
                "stroke": hex_color,     # Border color
                "stroke-width": 2,
                "stroke-opacity": 1.0,
                "fill": "none",          # NO FILL
                "fill-opacity": 0.0      # Completely transparent
            },
            "geometry": {
                "type": "Polygon",  # MUST be Polygon for Copernicus
                "coordinates": [polygon_coords]
            }
        })
    
    # CRITICAL: DO NOT ADD ANY POINT FEATURES
    # Copernicus only accepts Polygon/MultiPolygon
    
    return {"type": "FeatureCollection", "features": features}

# Authentication Routes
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
            full_name=full_name,
            subscription_type='trial',
            subscription_expiry=datetime.utcnow() + timedelta(days=30),
            payment_status='trial'
        )
        user.password_hash = bcrypt.generate_password_hash(password).decode('utf-8')
        
        db.session.add(user)
        db.session.commit()
        
        # Send welcome email
        welcome_subject = "Welcome to MYGeoSync - 30-Day Free Trial Started"
        welcome_body = f"""
Welcome {full_name}!

Your 30-day free trial of MYGeoSync has been activated.

Account Details:
- Email: {email}
- Company: {company_name}
- Trial Expires: {(datetime.utcnow() + timedelta(days=30)).strftime('%Y-%m-%d')}

Get started by uploading your coordinate files.

For support, email: {app.config['MAIL_USERNAME'] or 'support@mygeosync.com'}

Thank you for choosing MYGeoSync!
        """
        send_email(email, welcome_subject, welcome_body)
        
        flash('Registration successful! 30-day free trial started.', 'success')
        return redirect(url_for('login'))
    
    return render_template('register.html')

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
            
            # Check subscription status
            if user.subscription_expiry < datetime.utcnow() and user.payment_status != 'paid':
                user.payment_status = 'overdue'
                user.is_active = False
                db.session.commit()
                flash('Your subscription has expired. Please renew to continue.', 'warning')
            else:
                flash(f'Welcome back, {user.full_name}!', 'success')
                
            return redirect(url_for('dashboard'))
        else:
            flash('Invalid email or password', 'error')
    
    return render_template('login.html')

@app.route('/forgot-password')
def forgot_password():
    return render_template_string('''
    <!DOCTYPE html>
    <html>
    <head>
        <title>Forgot Password - MYGeoSync</title>
        <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.1.3/dist/css/bootstrap.min.css" rel="stylesheet">
        <style>
            body { background: linear-gradient(135deg, #667eea 0%, #764ba2 100%); min-height: 100vh; padding: 20px; }
            .card { border: none; border-radius: 15px; box-shadow: 0 10px 30px rgba(0,0,0,0.2); }
        </style>
    </head>
    <body>
        <div class="container">
            <div class="row justify-content-center">
                <div class="col-md-6">
                    <div class="card">
                        <div class="card-header bg-warning text-dark text-center py-4">
                            <h3><i class="fas fa-key me-2"></i>Reset Password</h3>
                        </div>
                        <div class="card-body p-4 text-center">
                            <div class="alert alert-info">
                                <strong>Password reset feature coming soon!</strong><br>
                                Please contact support at {app.config['MAIL_USERNAME'] or 'support@mygeosync.com'} to reset your password.
                            </div>
                            <a href="{{ url_for('login') }}" class="btn btn-primary w-100">Back to Login</a>
                        </div>
                    </div>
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
    flash('You have been logged out successfully', 'success')
    return redirect(url_for('login'))

# Main Application Routes
@app.route('/')
def home():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard'))
    return redirect(url_for('login'))

@app.route('/dashboard')
@login_required
def dashboard():
    # Check subscription status
    if current_user.subscription_expiry < datetime.utcnow() and current_user.payment_status != 'paid':
        current_user.is_active = False
        current_user.payment_status = 'overdue'
        db.session.commit()
        flash('Your subscription has expired. Please renew to continue using the service.', 'error')
        return redirect(url_for('account'))
    
    # Get user's conversion history
    recent_conversions = ConversionRecord.query.filter_by(user_id=current_user.id)\
        .order_by(ConversionRecord.conversion_date.desc())\
        .limit(10).all()
    
    # Calculate days remaining
    days_remaining = (current_user.subscription_expiry - datetime.utcnow()).days
    days_remaining = max(0, days_remaining)
    
    # Total conversions
    total_conversions = ConversionRecord.query.filter_by(user_id=current_user.id).count()
    total_points = db.session.query(db.func.sum(ConversionRecord.points_converted))\
        .filter(ConversionRecord.user_id == current_user.id).scalar() or 0
    
    return render_template('dashboard.html', 
                         recent_conversions=recent_conversions,
                         days_remaining=days_remaining,
                         total_conversions=total_conversions,
                         total_points=total_points)

@app.route('/converter')
@login_required
def converter():
    # Check subscription
    if current_user.subscription_expiry < datetime.utcnow() and current_user.payment_status != 'paid':
        flash('Your subscription has expired. Please renew to continue using the service.', 'error')
        return redirect(url_for('account'))
    
    return render_template('converter.html', pyproj_available=PYPROJ_AVAILABLE)

@app.route('/convert', methods=['POST'])
@login_required
def convert():
    try:
        # Check subscription
        if current_user.subscription_expiry < datetime.utcnow() and current_user.payment_status != 'paid':
            flash('Your subscription has expired.', 'error')
            return redirect(url_for('converter'))
        
        # DEBUG: Print what files we received
        print(f"DEBUG: Request files received: {request.files}")
        
        if 'file' not in request.files:
            print("DEBUG: No 'file' in request.files")
            flash('No file uploaded', 'error')
            return redirect(url_for('converter'))
        
        files = request.files.getlist('file')
        print(f"DEBUG: Files list length: {len(files)}")
        
        valid_files = [f for f in files if f.filename != '']
        
        if not valid_files:
            print("DEBUG: No valid files after filtering")
            flash('No file selected', 'error')
            return redirect(url_for('converter'))
        
        print(f"DEBUG: Valid files: {[f.filename for f in valid_files]}")

        show_points = request.form.get('show_points') == 'true'
        show_labels = request.form.get('show_labels') == 'true'
        line_color = request.form.get('line_color', 'ff0000ff')

        # Create output directory
        output_dir = tempfile.mkdtemp()
        files_to_zip = []
        
        total_files = 0
        total_points = 0
        base_names = []
        
        for file in valid_files:
            total_files += 1
            
            # Check file extension
            if not file.filename.lower().endswith('.csv'):
                flash(f'Only CSV files are accepted. {file.filename} is not a CSV file.', 'error')
                continue
            
            try:
                # Read and process CSV file
                points_data = []
                content = file.read().decode('utf-8-sig').splitlines()
                file.seek(0)  # Reset file pointer for later use
                
                # Try different CSV delimiters
                csv_reader = csv.reader(content)
                headers = [h.strip().replace('\ufeff', '').replace(' ', '').upper() for h in next(csv_reader)]
                
                # Check for required columns
                required_cols = ['ID', 'STATION', 'X', 'Y']
                variations = {
                    'ID': ['ID', 'POINTID', 'POINT', 'NUMBER'],
                    'STATION': ['STATION', 'STATIONNAME', 'NAME', 'LABEL', 'POINTNAME'],
                    'X': ['X', 'XCOORD'],
                    'Y': ['Y', 'YCOORD']
                }
                
                col_mapping = {}
                missing_cols = []
                
                for req_col in required_cols:
                    found = False
                    for variation in variations[req_col]:
                        if variation in headers:
                            col_mapping[req_col] = headers.index(variation)
                            found = True
                            break
                    if not found:
                        missing_cols.append(req_col)
                
                if missing_cols:
                    flash(f'Missing required columns in {file.filename}: {", ".join(missing_cols)}. Required columns: ID, Station, Xcoord, Ycoord', 'error')
                    continue
                
                # Process rows
                for row_num, row in enumerate(csv_reader, 2):
                    if len(row) < max(col_mapping.values()) + 1:
                        continue
                        
                    try:
                        # Try to parse ID as integer
                        point_id_str = str(row[col_mapping['ID']]).strip()
                        if not point_id_str:
                            continue
                        point_id = int(float(point_id_str)) if point_id_str.replace('.', '', 1).isdigit() else row_num
                        
                        station = str(row[col_mapping['STATION']]).strip()
                        x_coord = float(row[col_mapping['X']])
                        y_coord = float(row[col_mapping['Y']])
                        
                        lat, lon = mrso_to_wgs84(x_coord, y_coord)
                        
                        points_data.append({
                            'ID': point_id,
                            'Station': station,
                            'Xcoord': round(x_coord, 6),
                            'Ycoord': round(y_coord, 6),
                            'Latitude': round(lat, 6),
                            'Longitude': round(lon, 6)
                        })
                    except (ValueError, IndexError) as e:
                        continue
                
                if not points_data:
                    flash(f'No valid coordinates found in {file.filename}. Please check your CSV format.', 'error')
                    continue

                total_points += len(points_data)

                # Create polygon
                polygon_coords = create_polygon_from_points(points_data)
                
                # Get base filename
                original_name = file.filename
                base_name = os.path.splitext(original_name)[0]
                base_names.append(base_name)
                
                # 1. CSV output
                csv_buffer = io.StringIO()
                csv_writer = csv.writer(csv_buffer)
                csv_writer.writerow(['ID', 'Station', 'Xcoord', 'Ycoord', 'Latitude', 'Longitude'])
                for point in points_data:
                    csv_writer.writerow([
                        point['ID'], 
                        point['Station'], 
                        f"{point['Xcoord']:.6f}", 
                        f"{point['Ycoord']:.6f}", 
                        f"{point['Latitude']:.6f}", 
                        f"{point['Longitude']:.6f}"
                    ])
                csv_output = os.path.join(output_dir, f'{base_name}_converted.csv')
                with open(csv_output, 'w', encoding='utf-8') as f:
                    f.write(csv_buffer.getvalue())
                files_to_zip.append((f'{base_name}_converted.csv', csv_output))
                
                # 2. KML output
                kml_content = create_kml_content(points_data, polygon_coords, base_name, line_color, show_points, show_labels)
                kml_output = os.path.join(output_dir, f'{base_name}_boundary.kml')
                with open(kml_output, 'w', encoding='utf-8') as f:
                    f.write(kml_content)
                files_to_zip.append((f'{base_name}_boundary.kml', kml_output))
                
                # 3. GeoJSON output (Copernicus compatible - NO POINTS, NO FILL)
                geojson_content = create_geojson_content(points_data, polygon_coords, line_color)
                geojson_output = os.path.join(output_dir, f'{base_name}_boundary.geojson')
                with open(geojson_output, 'w', encoding='utf-8') as f:
                    json.dump(geojson_content, f, indent=2)
                files_to_zip.append((f'{base_name}_boundary.geojson', geojson_output))
                
            except Exception as e:
                flash(f'Error processing {file.filename}: {str(e)}', 'error')
                continue

        if not files_to_zip:
            flash('No valid files to process', 'error')
            return redirect(url_for('converter'))
        
        # Create ZIP file with consistent naming
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        zip_filename = f'MYGeoSync_Conversion_{timestamp}.zip'
        zip_output = os.path.join(output_dir, zip_filename)
        
        with zipfile.ZipFile(zip_output, 'w') as zipf:
            for display_name, file_path in files_to_zip:
                zipf.write(file_path, display_name)
        
        # Record the conversion
        conversion_record = ConversionRecord(
            user_id=current_user.id,
            filename=', '.join([f.filename for f in valid_files]),
            points_converted=total_points,
            file_size=sum([len(f.read()) for f in valid_files]),
            zip_filename=zip_filename,
            status='completed'
        )
        db.session.add(conversion_record)
        db.session.commit()
        
        if total_files == 1:
            flash(f'Successfully converted {total_points} coordinates from 1 file! Downloading ZIP with CSV, KML, and GeoJSON files.', 'success')
        else:
            flash(f'Successfully converted {total_points} coordinates from {total_files} files! Downloading ZIP with all converted files.', 'success')
        
        return send_file(
            zip_output,
            as_attachment=True,
            download_name=zip_filename,
            mimetype='application/zip'
        )
    
    except Exception as e:
        flash(f'Error processing files: {str(e)}', 'error')
        return redirect(url_for('converter'))

# History Routes (Renamed from Projects)
@app.route('/history')
@login_required
def history():
    user_conversions = ConversionRecord.query.filter_by(user_id=current_user.id)\
        .order_by(ConversionRecord.conversion_date.desc())\
        .all()
    return render_template('history.html', conversions=user_conversions)

# Enhanced Account Management with Payment Tracking
@app.route('/account', methods=['GET', 'POST'])
@login_required
def account():
    if request.method == 'POST':
        current_user.full_name = request.form.get('full_name')
        current_user.company_name = request.form.get('company_name')
        current_user.email = request.form.get('email')
        current_user.phone = request.form.get('phone')
        
        new_password = request.form.get('new_password')
        if new_password:
            current_user.password_hash = bcrypt.generate_password_hash(new_password).decode('utf-8')
        
        db.session.commit()
        flash('Account updated successfully', 'success')
        return redirect(url_for('account'))
    
    days_remaining = (current_user.subscription_expiry - datetime.utcnow()).days
    days_remaining = max(0, days_remaining)
    
    # Get user's full conversion history
    all_conversions = ConversionRecord.query.filter_by(user_id=current_user.id)\
        .order_by(ConversionRecord.conversion_date.desc())\
        .all()
    
    return render_template('account.html', 
                         days_remaining=days_remaining, 
                         all_conversions=all_conversions)

# Enhanced Admin Routes with Payment Management
@app.route('/admin')
@login_required
def admin_dashboard():
    if not current_user.is_admin:
        flash('Admin access required', 'error')
        return redirect(url_for('dashboard'))
    
    # Admin statistics
    total_users = User.query.count()
    active_users = User.query.filter_by(is_active=True).count()
    total_conversions = ConversionRecord.query.count()
    total_points = db.session.query(db.func.sum(ConversionRecord.points_converted)).scalar() or 0
    
    # Payment statistics
    paid_users = User.query.filter_by(payment_status='paid').count()
    trial_users = User.query.filter_by(payment_status='trial').count()
    overdue_users = User.query.filter_by(payment_status='overdue').count()
    
    # Recent conversions
    recent_conversions = ConversionRecord.query\
        .join(User)\
        .order_by(ConversionRecord.conversion_date.desc())\
        .limit(20).all()
    
    return render_template('admin_dashboard.html', 
                         total_users=total_users, 
                         active_users=active_users,
                         total_conversions=total_conversions, 
                         total_points=total_points,
                         paid_users=paid_users,
                         trial_users=trial_users,
                         overdue_users=overdue_users,
                         recent_conversions=recent_conversions)

@app.route('/admin/users')
@login_required
def admin_users():
    if not current_user.is_admin:
        flash('Admin access required', 'error')
        return redirect(url_for('dashboard'))
    
    users = User.query.all()
    return render_template('admin_users.html', users=users)

@app.route('/admin/mark_paid/<int:user_id>', methods=['POST'])
@login_required
def admin_mark_paid(user_id):
    if not current_user.is_admin:
        flash('Admin access required', 'error')
        return redirect(url_for('dashboard'))
    
    user = User.query.get_or_404(user_id)
    user.payment_status = 'paid'
    user.last_payment_date = datetime.utcnow()
    user.subscription_expiry = datetime.utcnow() + timedelta(days=365)  # Extend 1 year
    user.is_active = True
    
    db.session.commit()
    
    # Send payment confirmation email
    subject = "MYGeoSync Payment Received - Subscription Activated"
    body = f"""
Dear {user.full_name},

Thank you for your payment! Your MYGeoSync subscription has been activated.

Subscription Details:
- Plan: Professional
- Expiry Date: {user.subscription_expiry.strftime('%Y-%m-%d')}
- Status: Active

You can now continue using all MYGeoSync features.

Thank you for your business!

MYGeoSync Team
    """
    send_email(user.email, subject, body)
    
    flash(f'Payment marked as received for {user.email}. Subscription extended by 1 year.', 'success')
    return redirect(url_for('admin_users'))

@app.route('/admin/extend_trial/<int:user_id>', methods=['POST'])
@login_required
def admin_extend_trial(user_id):
    if not current_user.is_admin:
        flash('Admin access required', 'error')
        return redirect(url_for('dashboard'))
    
    user = User.query.get_or_404(user_id)
    user.subscription_expiry = user.subscription_expiry + timedelta(days=30)
    user.payment_status = 'trial'
    user.is_active = True
    db.session.commit()
    
    flash(f'Trial extended for {user.email}', 'success')
    return redirect(url_for('admin_users'))

@app.route('/admin/toggle_user/<int:user_id>', methods=['POST'])
@login_required
def admin_toggle_user(user_id):
    if not current_user.is_admin:
        flash('Admin access required', 'error')
        return redirect(url_for('dashboard'))
    
    user = User.query.get_or_404(user_id)
    user.is_active = not user.is_active
    db.session.commit()
    
    flash(f'User {user.email} {"activated" if user.is_active else "deactivated"}', 'success')
    return redirect(url_for('admin_users'))

# Support Ticket System with Email
@app.route('/support', methods=['GET', 'POST'])
@login_required
def support():
    if request.method == 'POST':
        subject = request.form.get('subject')
        message = request.form.get('message')
        
        ticket = SupportTicket(
            user_id=current_user.id,
            subject=subject,
            message=message
        )
        db.session.add(ticket)
        db.session.commit()
        
        # Send email notification to admin
        admin_subject = f"MYGeoSync Support Ticket: {subject}"
        admin_body = f"""
New support ticket from {current_user.full_name} ({current_user.email}):

Subject: {subject}
Message: {message}

Ticket ID: {ticket.id}

Please respond within 24 hours.
        """
        # Send to configured admin email or fallback to MAIL_USERNAME
        admin_email = app.config['MAIL_USERNAME']
        if admin_email:
            send_email(admin_email, admin_subject, admin_body)
        
        flash('Support ticket submitted successfully! We will contact you soon.', 'success')
        return redirect(url_for('dashboard'))
    
    tickets = SupportTicket.query.filter_by(user_id=current_user.id)\
        .order_by(SupportTicket.created_date.desc())\
        .all()
    
    return render_template('support.html', tickets=tickets)

# Background task to check payment reminders (simple version)
@app.before_request
def check_payment_reminders():
    # Simple reminder system - runs on first request each day
    if not hasattr(app, 'last_reminder_check'):
        app.last_reminder_check = datetime.utcnow().date()
    
    current_date = datetime.utcnow().date()
    if current_date > app.last_reminder_check:
        check_and_send_payment_reminders()
        app.last_reminder_check = current_date
        
@app.route('/sample_csv')
def sample_csv():
    """Provide a sample CSV file for users to download"""
    sample_content = """ID,Station,X,Y
1,A,334567.890,123456.789
2,B,334568.123,123457.456
3,C,334569.789,123458.123
4,D,334570.456,123459.789
5,E,334571.123,123460.456
6,F,334572.789,123461.123
7,G,334573.456,123462.789
8,H,334574.123,123463.456
9,I,334575.789,123464.123
10,J,334576.456,123465.789"""
    
    # Create a response with the CSV file
    response = make_response(sample_content)
    response.headers["Content-Disposition"] = "attachment; filename=mygeosync_sample.csv"
    response.headers["Content-Type"] = "text/csv"
    return response

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 10000))
    print("=" * 60)
    print("🌍 MYGeoSync - Professional Coordinate Conversion Platform")
    print("=" * 60)
    print(f"✅ Admin: admin@mygeosync.com / admin123")
    print(f"📍 Starting server at: http://localhost:{port}")
    print(f"💰 Payment Tracking: Enabled")
    print(f"📧 Email System: {'Enabled' if app.config['MAIL_USERNAME'] else 'Disabled - Set MAIL_USERNAME'}")
    print(f"📁 File Format: CSV only (requires ID, Station, Xcoord, Ycoord)")
    print("✨ Enhanced Features:")
    print("   • History tab for past conversions")
    print("   • CSV-only file support")
    print("   • Payment status tracking")
    print("   • Automated email reminders") 
    print("=" * 60)
    app.run(host='0.0.0.0', port=port, debug=False)