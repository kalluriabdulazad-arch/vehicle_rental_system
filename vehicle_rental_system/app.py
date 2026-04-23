import os, sqlite3, random, time, smtplib, hashlib, hmac, uuid
from flask import Flask, render_template, request, redirect, session, jsonify, send_file
from werkzeug.security import generate_password_hash, check_password_hash
from twilio.rest import Client
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from dotenv import load_dotenv
import razorpay
from datetime import datetime, timedelta
from io import BytesIO
from datetime import datetime
from reportlab.lib.pagesizes import letter
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, PageBreak
from reportlab.lib.units import inch

# Load environment variables from .env file
load_dotenv()

app = Flask(__name__)
app.secret_key = os.getenv('FLASK_SECRET_KEY', 'dev-secret-key-change-this')

# Gmail configuration for sending OTP via Email
GMAIL_EMAIL = os.getenv('GMAIL_EMAIL', 'your-email@gmail.com')
GMAIL_APP_PASSWORD = os.getenv('GMAIL_APP_PASSWORD', 'your-app-password')

# Razorpay Configuration
RAZORPAY_KEY_ID = os.getenv('RAZORPAY_KEY_ID', 'your-key-id')
RAZORPAY_KEY_SECRET = os.getenv('RAZORPAY_KEY_SECRET', 'your-key-secret')
razorpay_client = razorpay.Client(auth=(RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET))

# ---------------- DB INIT ----------------
def init_db():
    conn = sqlite3.connect('database.db')
    c = conn.cursor()
    c.execute("CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, username TEXT, password TEXT)")
    c.execute("CREATE TABLE IF NOT EXISTS vehicles (id INTEGER PRIMARY KEY, name TEXT, price INTEGER, available INTEGER)")
    
    # Drop and recreate bookings table with new schema
    c.execute("DROP TABLE IF EXISTS bookings")
    c.execute("""CREATE TABLE bookings (
        id INTEGER PRIMARY KEY,
        user_id INTEGER,
        vehicle_id INTEGER,
        name TEXT,
        email TEXT,
        mobile TEXT,
        duration INTEGER,
        total_price INTEGER,
        status TEXT DEFAULT 'active',
        booking_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        return_date TEXT,
        callback_time TEXT,
        callback_notes TEXT,
        callback_status TEXT,
        cancellation_reason TEXT,
        cancellation_notes TEXT,
        refund_amount INTEGER DEFAULT 0,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY(user_id) REFERENCES users(id),
        FOREIGN KEY(vehicle_id) REFERENCES vehicles(id)
    )""")
    
    # Support tickets table
    c.execute("""CREATE TABLE IF NOT EXISTS support_tickets (
        id INTEGER PRIMARY KEY,
        user_id INTEGER,
        subject TEXT,
        message TEXT,
        status TEXT DEFAULT 'open',
        priority TEXT DEFAULT 'medium',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY(user_id) REFERENCES users(id)
    )""")
    
    # Support replies table
    c.execute("""CREATE TABLE IF NOT EXISTS support_replies (
        id INTEGER PRIMARY KEY,
        ticket_id INTEGER,
        user_id INTEGER,
        reply_text TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY(ticket_id) REFERENCES support_tickets(id),
        FOREIGN KEY(user_id) REFERENCES users(id)
    )""")

    # Payments table for tracking Razorpay payments
    c.execute("""CREATE TABLE IF NOT EXISTS payments (
        id INTEGER PRIMARY KEY,
        user_id INTEGER,
        booking_id INTEGER,
        razorpay_order_id TEXT,
        razorpay_payment_id TEXT,
        razorpay_signature TEXT,
        amount INTEGER,
        status TEXT DEFAULT 'pending',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY(user_id) REFERENCES users(id),
        FOREIGN KEY(booking_id) REFERENCES bookings(id)
    )""")

    # Ratings and reviews table
    c.execute("""CREATE TABLE IF NOT EXISTS ratings (
        id INTEGER PRIMARY KEY,
        user_id INTEGER,
        booking_id INTEGER,
        vehicle_id INTEGER,
        rating INTEGER CHECK(rating >= 1 AND rating <= 5),
        review_text TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY(user_id) REFERENCES users(id),
        FOREIGN KEY(booking_id) REFERENCES bookings(id),
        FOREIGN KEY(vehicle_id) REFERENCES vehicles(id)
    )""")

    # Pickup locations table
    c.execute("""CREATE TABLE IF NOT EXISTS pickup_locations (
        id INTEGER PRIMARY KEY,
        name TEXT NOT NULL,
        address TEXT NOT NULL,
        city TEXT NOT NULL,
        latitude REAL,
        longitude REAL,
        phone TEXT,
        opening_time TEXT,
        closing_time TEXT,
        available_for_pickup BOOLEAN DEFAULT 1,
        available_for_return BOOLEAN DEFAULT 1,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )""")

    # Pickup scheduling & callback tracking
    c.execute("""CREATE TABLE IF NOT EXISTS pickup_schedules (
        id INTEGER PRIMARY KEY,
        booking_id INTEGER NOT NULL,
        pickup_location_id INTEGER NOT NULL,
        return_location_id INTEGER,
        pickup_datetime TIMESTAMP,
        return_datetime TIMESTAMP,
        pickup_type TEXT DEFAULT 'self',
        pickup_token TEXT,
        agent_name TEXT,
        agent_phone TEXT,
        callback_time TIMESTAMP,
        reminders_sent TEXT DEFAULT '',
        status TEXT DEFAULT 'scheduled',
        notes TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY(booking_id) REFERENCES bookings(id),
        FOREIGN KEY(pickup_location_id) REFERENCES pickup_locations(id),
        FOREIGN KEY(return_location_id) REFERENCES pickup_locations(id)
    )""")
    # Backfill schema for existing DBs
    try:
        c.execute("ALTER TABLE pickup_schedules ADD COLUMN pickup_token TEXT")
    except sqlite3.OperationalError:
        pass

    # Vehicle condition check-in/out
    c.execute("""CREATE TABLE IF NOT EXISTS vehicle_conditions (
        id INTEGER PRIMARY KEY,
        booking_id INTEGER NOT NULL,
        check_type TEXT,
        fuel_level TEXT,
        mileage INTEGER,
        scratches INTEGER DEFAULT 0,
        dents INTEGER DEFAULT 0,
        interior_condition TEXT,
        photo_path TEXT,
        notes TEXT,
        checked_by TEXT,
        checked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY(booking_id) REFERENCES bookings(id)
    )""")

    # Insurance & add-ons
    c.execute("""CREATE TABLE IF NOT EXISTS booking_addons (
        id INTEGER PRIMARY KEY,
        booking_id INTEGER NOT NULL,
        addon_type TEXT,
        addon_name TEXT,
        addon_price INTEGER,
        quantity INTEGER DEFAULT 1,
        added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY(booking_id) REFERENCES bookings(id)
    )""")

    # Loyalty & rewards
    c.execute("""CREATE TABLE IF NOT EXISTS loyalty_points (
        id INTEGER PRIMARY KEY,
        user_id INTEGER NOT NULL,
        points INTEGER DEFAULT 0,
        total_spent INTEGER DEFAULT 0,
        referral_code TEXT,
        tier TEXT DEFAULT 'bronze',
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY(user_id) REFERENCES users(id)
    )""")

    # Insert default pickup locations if not exists
    c.execute("SELECT COUNT(*) FROM pickup_locations")
    if c.fetchone()[0] == 0:
        locations = [
            ('Kempegowda Intl Airport', 'NH44, Devanahalli, Bangalore', 'Bangalore', 13.1979, 77.7066, '+91-080-4100-1234', '06:00', '23:00', 1, 1),
            ('MG Road Hub', 'MG Road, Bengaluru Central', 'Bangalore', 12.9752, 77.6068, '+91-080-2222-5678', '09:00', '21:00', 1, 1),
            ('Electronic City', 'Electronics City Phase 1, Bangalore', 'Bangalore', 12.8453, 77.6601, '+91-080-3333-7890', '08:00', '20:00', 1, 1),
            ('Whitefield Center', 'Old Madras Road, Whitefield', 'Bangalore', 12.9699, 77.7493, '+91-080-4444-9012', '09:00', '22:00', 1, 1),
            ('Jayanagar Station', 'Jayanagar 4th Block, Bangalore', 'Bangalore', 12.9260, 77.5963, '+91-080-5555-3456', '07:00', '23:00', 1, 1),
        ]
        for loc in locations:
            c.execute("""INSERT INTO pickup_locations (name, address, city, latitude, longitude, phone, opening_time, closing_time, available_for_pickup, available_for_return) 
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""", loc)

    # reset vehicles
    c.execute("DELETE FROM vehicles")
    
    # Cars - ₹5000
    c.execute("INSERT INTO vehicles VALUES (NULL,'Car',5000,1)")
    c.execute("INSERT INTO vehicles VALUES (NULL,'Swift',5000,1)")
    c.execute("INSERT INTO vehicles VALUES (NULL,'Innova',5000,1)")
    c.execute("INSERT INTO vehicles VALUES (NULL,'Fortuner',5000,1)")
    
    # Bikes - ₹3000
    c.execute("INSERT INTO vehicles VALUES (NULL,'Bike',3000,1)")
    c.execute("INSERT INTO vehicles VALUES (NULL,'Royal Enfield',3000,1)")
    c.execute("INSERT INTO vehicles VALUES (NULL,'Honda CB350',3000,1)")
    c.execute("INSERT INTO vehicles VALUES (NULL,'Bajaj Dominar',3000,1)")
    
    # Scooters - ₹1500
    c.execute("INSERT INTO vehicles VALUES (NULL,'Scooter',1500,1)")
    c.execute("INSERT INTO vehicles VALUES (NULL,'Activa',1500,1)")
    c.execute("INSERT INTO vehicles VALUES (NULL,'Jupiter',1500,1)")
    c.execute("INSERT INTO vehicles VALUES (NULL,'Access 125',1500,1)")

    conn.commit()
    conn.close()

init_db()

def get_db_connection():
    conn = sqlite3.connect('database.db')
    conn.row_factory = sqlite3.Row
    return conn

# ---------------- HOME ----------------
@app.route('/')
def home():
    return render_template('index.html')

# ---------------- LOGIN ----------------
@app.route('/login', methods=['GET','POST'])
def login():
    if request.method == 'POST':
        conn = sqlite3.connect('database.db')
        c = conn.cursor()

        c.execute("SELECT * FROM users WHERE username=?",
                  (request.form['username'],))
        user = c.fetchone()
        conn.close()

        if user and check_password_hash(user[2], request.form['password']):
            session['user_id'] = user[0]
            return redirect('/dashboard')
        else:
            return render_template('login.html', error="Invalid username or password")

    return render_template('login.html')

# ---------------- REGISTER ----------------
@app.route('/register', methods=['GET','POST'])
def register():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '').strip()
        confirm_password = request.form.get('confirm_password', '').strip()
        
        # Validation
        if not username or not password:
            return render_template('register.html', error="Username and password are required")
        
        if len(username) < 3:
            return render_template('register.html', error="Username must be at least 3 characters")
        
        if len(password) < 4:
            return render_template('register.html', error="Password must be at least 4 characters")
        
        if password != confirm_password:
            return render_template('register.html', error="Passwords do not match")
        
        conn = sqlite3.connect('database.db')
        c = conn.cursor()
        
        # Check if username already exists
        c.execute("SELECT * FROM users WHERE username=?", (username,))
        if c.fetchone():
            conn.close()
            return render_template('register.html', error="Username already exists")
        
        # Insert new user with hashed password
        try:
            hashed_password = generate_password_hash(password, method='pbkdf2:sha256')
            c.execute("INSERT INTO users (username, password) VALUES (?, ?)", 
                     (username, hashed_password))
            conn.commit()
            conn.close()
            
            return render_template('register.html', success="Registration successful! Redirecting to login...")
        except Exception as e:
            conn.close()
            return render_template('register.html', error=f"Registration failed: {str(e)}")
    
    return render_template('register.html')

# ---------------- LOGOUT ----------------
@app.route('/logout')
def logout():
    session.clear()
    return redirect('/')

# ---------------- DASHBOARD ----------------
@app.route('/dashboard')
def dashboard():
    if 'user_id' not in session:
        return redirect('/login')

    conn = sqlite3.connect('database.db')
    c = conn.cursor()
    c.execute("SELECT * FROM vehicles")
    vehicles = c.fetchall()

    c.execute("SELECT id, name, address, city FROM pickup_locations WHERE available_for_pickup = 1 ORDER BY city, name")
    pickup_locations = c.fetchall()
    conn.close()

    return render_template('dashboard.html', vehicles=vehicles, pickup_locations=pickup_locations)

# ---------------- BOOK PAGE ----------------
@app.route('/book/<int:vehicle_id>')
def book_page(vehicle_id):
    if 'user_id' not in session:
        return redirect('/login')

    print("DEBUG Vehicle ID:", vehicle_id)

    conn = sqlite3.connect('database.db')
    c = conn.cursor()
    c.execute("SELECT * FROM vehicles WHERE id=?", (vehicle_id,))
    vehicle = c.fetchone()
    conn.close()

    return render_template('book_vehicle.html', vehicle=vehicle)

# ---------------- HISTORY (FIXED) ----------------
@app.route('/history')
def history():
    if 'user_id' not in session:
        return redirect('/login')

    search_query = request.args.get('search', '').strip()
    filter_type = request.args.get('filter', 'all')
    
    conn = sqlite3.connect('database.db')
    c = conn.cursor()

    # Build query based on filters
    query = """
        SELECT bookings.id, vehicles.name, bookings.name, bookings.email, 
               bookings.mobile, bookings.duration, bookings.total_price,
               bookings.created_at, vehicles.price
        FROM bookings
        JOIN vehicles ON bookings.vehicle_id = vehicles.id
        WHERE bookings.user_id=?
    """
    
    params = [session['user_id']]
    
    # Add search filter by vehicle name
    if search_query:
        query += " AND vehicles.name LIKE ?"
        params.append(f"%{search_query}%")
    
    query += " ORDER BY bookings.created_at DESC"
    
    c.execute(query, params)
    history = c.fetchall()
    conn.close()

    return render_template('history.html', history=history, search_query=search_query)

# ---------------- ADMIN (FIXED) ----------------
@app.route('/admin')
def admin():
    conn = sqlite3.connect('database.db')
    c = conn.cursor()

    c.execute("SELECT * FROM users")
    users = c.fetchall()

    c.execute("""
        SELECT users.username, vehicles.name, vehicles.price
        FROM bookings
        JOIN users ON bookings.user_id = users.id
        JOIN vehicles ON bookings.vehicle_id = vehicles.id
    """)
    bookings = c.fetchall()

    conn.close()

    return render_template('admin.html', users=users, bookings=bookings)

# ================= OTP FUNCTIONALITY =================

@app.route('/send_otp', methods=['POST'])
def send_otp():
    """Generate and send OTP via Email using Gmail"""
    try:
        email = request.form.get('email')
        name = request.form.get('name')
        
        if not email:
            return jsonify({"status": "error", "message": "Email is required"}), 400
        
        # Generate 6-digit OTP
        otp = str(random.randint(100000, 999999))
        
        # Store OTP in session with timestamp (valid for 5 minutes)
        session['otp'] = otp
        session['otp_time'] = time.time()
        session['otp_email'] = email
        
        # Send OTP via Email using Gmail
        try:
            print(f"\n{'='*60}")
            print(f"Attempting to send OTP to: {email}")
            print(f"From: {GMAIL_EMAIL}")
            print(f"OTP: {otp}")
            print(f"{'='*60}\n")
            
            # Create email message
            msg = MIMEMultipart()
            msg['From'] = GMAIL_EMAIL
            msg['To'] = email
            msg['Subject'] = "🚗 Vehicle Rental - OTP Verification"
            
            # HTML email body
            body = f"""
            <html>
                <body style="font-family: Arial, sans-serif; background-color: #f5f5f5; padding: 20px;">
                    <div style="background-color: white; padding: 30px; border-radius: 10px; max-width: 500px; margin: 0 auto;">
                        <h2 style="color: #ff7e5f;">🚗 Vehicle Rental Booking</h2>
                        <p>Hi <strong>{name}</strong>,</p>
                        <p>Your One-Time Password (OTP) for vehicle booking is:</p>
                        <div style="background-color: #f0f0f0; padding: 15px; text-align: center; border-radius: 8px; margin: 20px 0;">
                            <h1 style="color: #ff7e5f; letter-spacing: 5px; margin: 0;">{otp}</h1>
                        </div>
                        <p style="color: #666;">
                            <strong>⏱️ Valid for 5 minutes</strong><br>
                            Do not share this OTP with anyone.
                        </p>
                        <hr style="border: none; border-top: 1px solid #ddd; margin: 20px 0;">
                        <p style="color: #999; font-size: 12px;">
                            If you didn't request this OTP, please ignore this email.
                        </p>
                    </div>
                </body>
            </html>
            """
            
            msg.attach(MIMEText(body, 'html'))
            
            # Send email via Gmail SMTP
            server = smtplib.SMTP('smtp.gmail.com', 587)
            server.starttls()
            server.login(GMAIL_EMAIL, GMAIL_APP_PASSWORD)
            server.send_message(msg)
            server.quit()
            
            print(f"✅ Email sent successfully to {email}\n")
            return jsonify({"status": "success", "message": f"✅ OTP sent to {email}"})
        
        except Exception as e:
            # Print detailed error for debugging
            error_msg = str(e)
            print(f"\n{'='*60}")
            print(f"❌ EMAIL ERROR: {error_msg}")
            print(f"Type: {type(e).__name__}")
            print(f"{'='*60}\n")
            
            return jsonify({"status": "error", "message": f"Failed to send OTP. Error: {error_msg}"})
    
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500


@app.route('/verify_otp', methods=['POST'])
def verify_otp():
    """Verify the OTP entered by user"""
    try:
        otp_entered = request.form.get('otp', '').strip()
        
        # Check if OTP exists in session
        if 'otp' not in session:
            return jsonify({"status": "error", "message": "❌ No OTP generated. Click 'Send OTP' first."})
        
        # Check if OTP is expired (5 minutes = 300 seconds)
        otp_age = time.time() - session.get('otp_time', 0)
        if otp_age > 300:
            session.pop('otp', None)
            return jsonify({"status": "error", "message": "❌ OTP expired. Request a new one."})
        
        # Verify OTP
        if otp_entered == session['otp']:
            session['otp_verified'] = True
            return jsonify({"status": "success", "message": "✅ OTP verified successfully!"})
        else:
            return jsonify({"status": "error", "message": "❌ Invalid OTP. Please try again."})
    
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500


@app.route('/book_vehicle', methods=['POST'])
def book_vehicle():
    """Complete vehicle booking"""
    try:
        if 'user_id' not in session:
            return redirect('/login')
        
        # Get form data
        vehicle_name = request.form.get('vehicle')
        name = request.form.get('name')
        email = request.form.get('email')
        mobile = request.form.get('mobile')
        duration = request.form.get('duration')
        
        # Handle file uploads
        photo = request.files.get('photo')
        aadhaar_file = request.files.get('aadhaar_file')
        pan_file = request.files.get('pan_file')
        
        # Create upload directory if not exists
        upload_dir = os.path.join('static', 'uploads')
        os.makedirs(upload_dir, exist_ok=True)
        
        # Save files
        photo_path = os.path.join(upload_dir, f"{session['user_id']}_photo.jpg")
        aadhaar_path = os.path.join(upload_dir, f"{session['user_id']}_aadhaar.pdf")
        pan_path = os.path.join(upload_dir, f"{session['user_id']}_pan.pdf")
        
        if photo:
            photo.save(photo_path)
        if aadhaar_file:
            aadhaar_file.save(aadhaar_path)
        if pan_file:
            pan_file.save(pan_path)
        
        # Get vehicle_id from database
        conn = sqlite3.connect('database.db')
        c = conn.cursor()
        c.execute("SELECT id FROM vehicles WHERE name=?", (vehicle_name,))
        vehicle = c.fetchone()
        
        if vehicle:
            vehicle_id = vehicle[0]
            # Get vehicle price
            c.execute("SELECT price FROM vehicles WHERE id=?", (vehicle_id,))
            vehicle_price = c.fetchone()[0]
            total_price = vehicle_price * int(duration) if duration else vehicle_price
            
            # Insert booking with all details
            c.execute("""INSERT INTO bookings 
                        (user_id, vehicle_id, name, email, mobile, duration, total_price, booking_date, status, created_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, 'active', CURRENT_TIMESTAMP)""", 
                     (session['user_id'], vehicle_id, name, email, mobile, duration, total_price))
            conn.commit()
            
            # Get the booking ID
            booking_id = c.lastrowid
            
            # Send booking confirmation email (non-blocking)
            booking_date = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            send_booking_confirmation_email(email, name, vehicle_name, duration, total_price, booking_date)
            
            # Add loyalty points for this booking
            add_loyalty_points(session['user_id'], total_price)
        
        
        conn.close()
        
        return redirect(f'/confirmation?booking_id={booking_id}')
    
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

# ================= PAYMENT INTEGRATION (RAZORPAY) =================

@app.route('/payment/initiate', methods=['POST'])
def initiate_payment():
    """Initiate Razorpay payment for booking"""
    try:
        if 'user_id' not in session:
            return jsonify({"status": "error", "message": "Unauthorized"}), 403
        
        booking_id = request.form.get('booking_id')
        amount = request.form.get('amount')  # Amount in paise
        user_id = session['user_id']
        
        if not booking_id or not amount:
            return jsonify({"status": "error", "message": "Missing booking_id or amount"}), 400
        
        # Create Razorpay order
        order_data = {
            "amount": int(amount),  # Amount in paise (₹100 = 10000 paise)
            "currency": "INR",
            "receipt": f"booking_{booking_id}",
            "notes": {
                "booking_id": booking_id,
                "user_id": user_id
            }
        }
        
        razorpay_order = razorpay_client.order.create(data=order_data)
        
        # Store payment record in database
        conn = sqlite3.connect('database.db')
        c = conn.cursor()
        c.execute("""
            INSERT INTO payments (user_id, booking_id, razorpay_order_id, amount, status)
            VALUES (?, ?, ?, ?, 'pending')
        """, (user_id, booking_id, razorpay_order['id'], amount))
        conn.commit()
        conn.close()
        
        # Return Razorpay order details for payment form
        return jsonify({
            "status": "success",
            "razorpay_order_id": razorpay_order['id'],
            "razorpay_key_id": RAZORPAY_KEY_ID,
            "amount": amount,
            "user_id": user_id
        })
    
    except Exception as e:
        print(f"❌ Payment initiation error: {str(e)}")
        return jsonify({"status": "error", "message": f"Payment failed: {str(e)}"}), 500


@app.route('/payment/verify', methods=['POST'])
def verify_payment():
    """Verify Razorpay payment signature"""
    try:
        if 'user_id' not in session:
            return jsonify({"status": "error", "message": "Unauthorized"}), 403
        
        razorpay_order_id = request.form.get('razorpay_order_id')
        razorpay_payment_id = request.form.get('razorpay_payment_id')
        razorpay_signature = request.form.get('razorpay_signature')
        booking_id = request.form.get('booking_id')
        
        # Verify signature
        body = f"{razorpay_order_id}|{razorpay_payment_id}"
        
        expected_signature = hmac.new(
            RAZORPAY_KEY_SECRET.encode(),
            body.encode(),
            hashlib.sha256
        ).hexdigest()
        
        if expected_signature != razorpay_signature:
            return jsonify({"status": "error", "message": "Payment verification failed"}), 400
        
        # Update payment status in database
        conn = sqlite3.connect('database.db')
        c = conn.cursor()
        
        c.execute("""
            UPDATE payments
            SET razorpay_payment_id = ?, razorpay_signature = ?, status = 'completed', updated_at = CURRENT_TIMESTAMP
            WHERE razorpay_order_id = ? AND user_id = ?
        """, (razorpay_payment_id, razorpay_signature, razorpay_order_id, session['user_id']))
        
        # Update booking status (optional - you can add a payment_status column to bookings table)
        c.execute("""
            UPDATE bookings
            SET payment_status = 'paid'
            WHERE id = ? AND user_id = ?
        """, (booking_id, session['user_id']))
        
        conn.commit()
        conn.close()
        
        print(f"✅ Payment verified successfully for booking {booking_id}")
        return jsonify({"status": "success", "message": "Payment verified! Booking confirmed."})
    
    except sqlite3.OperationalError:
        # payment_status column doesn't exist yet, that's ok
        return jsonify({"status": "success", "message": "Payment verified! Booking confirmed."})
    except Exception as e:
        print(f"❌ Payment verification error: {str(e)}")
        return jsonify({"status": "error", "message": f"Verification failed: {str(e)}"}), 500

# ================= END PAYMENT INTEGRATION =================

# --------- CONFIRMATION PAGE ---------
@app.route('/confirmation')
def confirmation():
    if 'user_id' not in session:
        return redirect('/login')
    
    booking_id = request.args.get('booking_id', 'N/A')
    return render_template('confirmation.html', booking_id=booking_id)

# --------- END CONFIRMATION PAGE ---------

# ================= EMAIL NOTIFICATIONS =================

def send_booking_confirmation_email(user_email, user_name, vehicle_name, duration, total_price, booking_date):
    """Send booking confirmation email to customer"""
    try:
        print(f"\n{'='*60}")
        print(f"Sending booking confirmation to: {user_email}")
        print(f"{'='*60}\n")
        
        msg = MIMEMultipart()
        msg['From'] = GMAIL_EMAIL
        msg['To'] = user_email
        msg['Subject'] = f"✅ Booking Confirmed - {vehicle_name}"
        
        # HTML email body
        body = f"""
        <html>
            <body style="font-family: Arial, sans-serif; background-color: #f5f5f5; padding: 20px;">
                <div style="background-color: white; padding: 30px; border-radius: 10px; max-width: 600px; margin: 0 auto;">
                    <h2 style="color: #667eea;">🎉 Booking Confirmed!</h2>
                    <p>Hi <strong>{user_name}</strong>,</p>
                    <p>Your vehicle rental booking has been successfully confirmed.</p>
                    
                    <div style="background-color: #f0f0f0; padding: 20px; border-radius: 8px; margin: 20px 0;">
                        <h3 style="color: #667eea; margin-top: 0;">Booking Details</h3>
                        <table style="width: 100%; border-collapse: collapse;">
                            <tr>
                                <td style="padding: 8px; color: #666;"><strong>Vehicle:</strong></td>
                                <td style="padding: 8px; color: #333;">{vehicle_name}</td>
                            </tr>
                            <tr style="background-color: white;">
                                <td style="padding: 8px; color: #666;"><strong>Duration:</strong></td>
                                <td style="padding: 8px; color: #333;">{duration} day(s)</td>
                            </tr>
                            <tr>
                                <td style="padding: 8px; color: #666;"><strong>Total Amount:</strong></td>
                                <td style="padding: 8px; color: #333; font-size: 18px;"><strong>₹{total_price}</strong></td>
                            </tr>
                            <tr style="background-color: white;">
                                <td style="padding: 8px; color: #666;"><strong>Booking Date:</strong></td>
                                <td style="padding: 8px; color: #333;">{booking_date}</td>
                            </tr>
                        </table>
                    </div>
                    
                    <p style="color: #666;">
                        <strong>Next Steps:</strong><br>
                        1. Our team will contact you shortly with pickup details<br>
                        2. Please have your documents ready (ID, License, etc.)<br>
                        3. Visit your dashboard to view booking details
                    </p>
                    
                    <hr style="border: none; border-top: 1px solid #ddd; margin: 20px 0;">
                    <p style="color: #999; font-size: 12px;">
                        Thank you for choosing Vehicle Rental!<br>
                        For support, reply to this email or visit our dashboard.
                    </p>
                </div>
            </body>
        </html>
        """
        
        msg.attach(MIMEText(body, 'html'))
        
        # Send email
        server = smtplib.SMTP('smtp.gmail.com', 587)
        server.starttls()
        server.login(GMAIL_EMAIL, GMAIL_APP_PASSWORD)
        server.send_message(msg)
        server.quit()
        
        print(f"✅ Booking confirmation email sent to {user_email}\n")
        return True
    
    except Exception as e:
        print(f"❌ Email error: {str(e)}\n")
        return False


def send_support_reply_email(support_email, support_name, ticket_subject, reply_text, ticket_id):
    """Send support reply notification email"""
    try:
        print(f"\n{'='*60}")
        print(f"Sending support reply email to: {support_email}")
        print(f"{'='*60}\n")
        
        msg = MIMEMultipart()
        msg['From'] = GMAIL_EMAIL
        msg['To'] = support_email
        msg['Subject'] = f"📧 Reply to your support ticket: {ticket_subject[:30]}"
        
        body = f"""
        <html>
            <body style="font-family: Arial, sans-serif; background-color: #f5f5f5; padding: 20px;">
                <div style="background-color: white; padding: 30px; border-radius: 10px; max-width: 600px; margin: 0 auto;">
                    <h2 style="color: #667eea;">🎧 Support Team Reply</h2>
                    <p>Hi <strong>{support_name}</strong>,</p>
                    <p>We have responded to your support ticket.</p>
                    
                    <div style="background-color: #f0f0f0; padding: 20px; border-radius: 8px; margin: 20px 0;">
                        <p style="margin: 0; color: #666;"><strong>Ticket:</strong> {ticket_subject}</p>
                        <hr style="border: none; border-top: 1px solid #ddd; margin: 15px 0;">
                        <p style="color: #333; line-height: 1.6;">{reply_text}</p>
                    </div>
                    
                    <p style="color: #666; margin-top: 20px;">
                        View your support ticket for more details (ID: {ticket_id})
                    </p>
                    
                    <hr style="border: none; border-top: 1px solid #ddd; margin: 20px 0;">
                    <p style="color: #999; font-size: 12px;">
                        Please reply to this email or log into your dashboard to continue the conversation.
                    </p>
                </div>
            </body>
        </html>
        """
        
        msg.attach(MIMEText(body, 'html'))
        
        server = smtplib.SMTP('smtp.gmail.com', 587)
        server.starttls()
        server.login(GMAIL_EMAIL, GMAIL_APP_PASSWORD)
        server.send_message(msg)
        server.quit()
        
        print(f"✅ Support reply email sent to {support_email}\n")
        return True
    
    except Exception as e:
        print(f"❌ Email error: {str(e)}\n")
        return False

# ================= END EMAIL NOTIFICATIONS =================

# ================= RATINGS & REVIEWS =================

@app.route('/booking/<int:booking_id>/rate', methods=['GET', 'POST'])
def rate_booking(booking_id):
    """Rate a booking/vehicle"""
    if 'user_id' not in session:
        return redirect('/login')
    
    conn = sqlite3.connect('database.db')
    c = conn.cursor()
    
    # Get booking details
    c.execute("""
        SELECT b.id, b.vehicle_id, b.user_id, v.name as vehicle_name, b.name as customer_name
        FROM bookings b
        JOIN vehicles v ON b.vehicle_id = v.id
        WHERE b.id = ? AND b.user_id = ?
    """, (booking_id, session['user_id']))
    
    booking = c.fetchone()
    
    if not booking:
        conn.close()
        return "Booking not found", 404
    
    if request.method == 'POST':
        rating = request.form.get('rating', 5)
        review_text = request.form.get('review_text', '')
        
        try:
            rating = int(rating)
            if rating < 1 or rating > 5:
                return jsonify({"status": "error", "message": "Rating must be between 1 and 5"}), 400
            
            # Check if already rated
            c.execute("SELECT id FROM ratings WHERE booking_id = ?", (booking_id,))
            if c.fetchone():
                conn.close()
                return jsonify({"status": "error", "message": "You have already rated this booking"}), 400
            
            # Insert rating
            c.execute("""
                INSERT INTO ratings (user_id, booking_id, vehicle_id, rating, review_text)
                VALUES (?, ?, ?, ?, ?)
            """, (session['user_id'], booking_id, booking[1], rating, review_text))
            
            conn.commit()
            conn.close()
            
            return jsonify({"status": "success", "message": "✅ Thank you for your rating!"})
        
        except Exception as e:
            conn.close()
            return jsonify({"status": "error", "message": str(e)}), 500
    
    # Check if already rated
    c.execute("SELECT rating, review_text FROM ratings WHERE booking_id = ?", (booking_id,))
    existing_rating = c.fetchone()
    conn.close()
    
    if existing_rating:
        return render_template('ratings.html', 
                              booking=booking, 
                              existing_rating=existing_rating[0],
                              existing_review=existing_rating[1],
                              already_rated=True)
    
    return render_template('ratings.html', booking=booking, already_rated=False)


@app.route('/vehicle/<int:vehicle_id>/ratings')
def vehicle_ratings(vehicle_id):
    """View all ratings for a vehicle"""
    conn = sqlite3.connect('database.db')
    c = conn.cursor()
    
    # Get vehicle info
    c.execute("SELECT id, name, price FROM vehicles WHERE id = ?", (vehicle_id,))
    vehicle = c.fetchone()
    
    if not vehicle:
        conn.close()
        return "Vehicle not found", 404
    
    # Get all ratings for this vehicle
    c.execute("""
        SELECT r.rating, r.review_text, r.created_at, u.username
        FROM ratings r
        JOIN users u ON r.user_id = u.id
        WHERE r.vehicle_id = ?
        ORDER BY r.created_at DESC
    """, (vehicle_id,))
    
    ratings_list = c.fetchall()
    
    # Calculate average rating
    c.execute("""
        SELECT COUNT(*) as total_ratings, AVG(rating) as average_rating
        FROM ratings
        WHERE vehicle_id = ?
    """, (vehicle_id,))
    
    stats = c.fetchone()
    total_ratings = stats[0] if stats[0] else 0
    average_rating = round(stats[1], 1) if stats[1] else 0
    
    conn.close()
    
    return render_template('ratings.html',
                          vehicle=vehicle,
                          ratings_list=ratings_list,
                          total_ratings=total_ratings,
                          average_rating=average_rating,
                          show_all_ratings=True)


@app.route('/my-ratings')
def my_ratings():
    """View user's own ratings"""
    if 'user_id' not in session:
        return redirect('/login')
    
    conn = sqlite3.connect('database.db')
    c = conn.cursor()
    
    # Get all ratings by current user
    c.execute("""
        SELECT r.id, r.rating, r.review_text, r.created_at, v.name as vehicle_name, b.id as booking_id
        FROM ratings r
        JOIN users u ON r.user_id = u.id
        JOIN vehicles v ON r.vehicle_id = v.id
        JOIN bookings b ON r.booking_id = b.id
        WHERE r.user_id = ?
        ORDER BY r.created_at DESC
    """, (session['user_id'],))
    
    my_ratings_list = c.fetchall()
    conn.close()
    
    return render_template('ratings.html', my_ratings_list=my_ratings_list, show_my_ratings=True)

# ================= END RATINGS & REVIEWS =================

# ================= PICKUP LOCATIONS & SCHEDULING =================

@app.route('/pickup-locations')
def get_pickup_locations():
    """Get all pickup locations with availability"""
    try:
        conn = sqlite3.connect('database.db')
        c = conn.cursor()
        
        c.execute("""
            SELECT id, name, address, city, latitude, longitude, phone, opening_time, closing_time
            FROM pickup_locations
            WHERE available_for_pickup = 1
            ORDER BY city, name
        """)
        
        locations = c.fetchall()
        conn.close()
        
        location_list = [
            {
                'id': loc[0],
                'name': loc[1],
                'address': loc[2],
                'city': loc[3],
                'lat': loc[4],
                'lng': loc[5],
                'phone': loc[6],
                'hours': f"{loc[7]} - {loc[8]}"
            }
            for loc in locations
        ]
        
        return jsonify({"status": "success", "locations": location_list})
    
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500


@app.route('/booking/<int:booking_id>')
def booking_details(booking_id):
    """Display booking details with all action options"""
    if 'user_id' not in session:
        return redirect('/login')
    
    try:
        with get_db_connection() as conn:
            c = conn.cursor()

            # Get booking details
            c.execute("""
                SELECT id, email, vehicle_id, mobile, duration, booking_date, total_price, status
                FROM bookings
                WHERE id = ? AND user_id = ?
            """, (booking_id, session['user_id']))

            booking = c.fetchone()
            if not booking:
                return "Booking not found", 404

            # Get vehicle name
            c.execute("SELECT name FROM vehicles WHERE id = ?", (booking['vehicle_id'],))
            vehicle = c.fetchone()
            vehicle_name = vehicle['name'] if vehicle else "Unknown"

            # Calculate loyalty points (1 point per ₹100)
            loyalty_points = int(booking['total_price'] / 100) if booking['total_price'] else 0

        # Format booking tuple for template
        booking_data = (
            booking[0],              # booking_id
            booking[1],              # email
            vehicle_name,            # vehicle_name
            booking[3],              # mobile
            booking[4],              # duration
            booking[5],              # booking_date
            booking[6],              # total_price
            booking[7]               # status
        )

        return render_template('booking_details.html', booking=booking_data, loyalty_points=loyalty_points)
        
    except Exception as e:
        print(f"Error fetching booking: {str(e)}")
        return "Error loading booking", 500


@app.route('/booking/<int:booking_id>/schedule', methods=['GET', 'POST'])
def schedule_pickup(booking_id):
    """Schedule pickup time and location"""
    if 'user_id' not in session:
        return redirect('/login')
    
    if request.method == 'POST':
        try:
            location_id = request.form.get('location_id')
            pickup_date = request.form.get('pickup_date')
            pickup_time = request.form.get('pickup_time')
            
            if not all([location_id, pickup_date, pickup_time]):
                return jsonify({"status": "error", "message": "All fields required"}), 400
            
            # Validate pickup mode: only self pickup is allowed
            pickup_type = request.form.get('pickup_type', 'self')
            if pickup_type.lower() != 'self':
                return jsonify({"status": "error", "message": "Only self pickup is allowed."}), 400

            pickup_datetime = f"{pickup_date}T{pickup_time}"
            pickup_token = uuid.uuid4().hex

            with get_db_connection() as conn:
                c = conn.cursor()

                # Get booking details
                c.execute("""
                    SELECT id, email, name FROM bookings 
                    WHERE id = ? AND user_id = ?
                """, (booking_id, session['user_id']))

                booking = c.fetchone()
                if not booking:
                    return jsonify({"status": "error", "message": "Booking not found"}), 404

                # Insert pickup schedule (force self pickup)
                c.execute("""
                    INSERT INTO pickup_schedules 
                    (booking_id, pickup_location_id, pickup_datetime, callback_time, status, pickup_type, pickup_token)
                    VALUES (?, ?, ?, ?, 'scheduled', 'self', ?)
                """, (booking_id, location_id, pickup_datetime, pickup_datetime, pickup_token))

                conn.commit()

            # Send callback notification email
            send_callback_notification(booking['name'], booking['email'], booking_id, pickup_datetime)
            
            # Send callback notification email
            send_callback_notification(booking[2], booking[1], booking_id, pickup_datetime)
            
            return jsonify({
                "status": "success", 
                "message": "✅ Pickup scheduled! Confirmation email sent. Please arrive at the selected location at pickup time.",
                "booking_id": booking_id
            })
        
        except Exception as e:
            print(f"Schedule error: {str(e)}")
            return jsonify({"status": "error", "message": str(e)}), 500
    
    return jsonify({"status": "error", "message": "Invalid request"}), 400


@app.route('/booking/<int:booking_id>/pickup-token')
def get_pickup_token(booking_id):
    if 'user_id' not in session:
        return redirect('/login')

    conn = sqlite3.connect('database.db')
    c = conn.cursor()
    c.execute("""
        SELECT pickup_token
        FROM pickup_schedules
        WHERE booking_id = ?
        ORDER BY id DESC
        LIMIT 1
    """, (booking_id,))
    record = c.fetchone()
    conn.close()

    if not record or not record[0]:
        return jsonify({"status": "error", "message": "No pickup schedule found"}), 404

    pickup_token = record[0]
    confirm_url = request.host_url.rstrip('/') + f"/booking/pickup/confirm/{pickup_token}"

    return jsonify({
        "status": "success",
        "pickup_token": pickup_token,
        "confirm_url": confirm_url
    })


@app.route('/booking/pickup/confirm/<token>')
def confirm_pickup(token):
    conn = sqlite3.connect('database.db')
    c = conn.cursor()
    c.execute("""
        SELECT id, booking_id, status
        FROM pickup_schedules
        WHERE pickup_token = ?
    """, (token,))
    schedule = c.fetchone()

    if not schedule:
        conn.close()
        return "Invalid or expired pickup token", 404

    if schedule[2] == 'completed':
        conn.close()
        return "Pickup already confirmed", 200

    c.execute("""
        UPDATE pickup_schedules
        SET status = 'completed'
        WHERE id = ?
    """, (schedule[0],))
    conn.commit()
    conn.close()

    return "Pickup confirmed successfully. Thank you for using our self-pickup service!"


@app.route('/booking/<int:booking_id>/callback', methods=['POST'])
def request_callback(booking_id):
    """Request callback from agent"""
    if 'user_id' not in session:
        return jsonify({"status": "error", "message": "Unauthorized"}), 403
    
    try:
        callback_time = request.form.get('callback_time')
        notes = request.form.get('notes', '')
        
        if not callback_time:
            return jsonify({"status": "error", "message": "Callback time required"}), 400
        
        conn = sqlite3.connect('database.db')
        c = conn.cursor()
        
        # Get booking details
        c.execute("""
            SELECT id, email, name FROM bookings 
            WHERE id = ? AND user_id = ?
        """, (booking_id, session['user_id']))
        
        booking = c.fetchone()
        if not booking:
            conn.close()
            return jsonify({"status": "error", "message": "Booking not found"}), 404
        
        # Update callback request
        c.execute("""
            UPDATE bookings
            SET callback_time = ?, callback_notes = ?, callback_status = 'requested'
            WHERE id = ?
        """, (callback_time, notes, booking_id))
        
        conn.commit()
        conn.close()
        
        # Send callback confirmation email
        send_callback_notification(booking[2], booking[1], booking_id, callback_time)
        
        return jsonify({
            "status": "success",
            "message": f"✅ Callback confirmed! We'll call you at {callback_time}. Check your email for confirmation."
        })
    
    except Exception as e:
        print(f"Callback error: {str(e)}")
        return jsonify({"status": "error", "message": str(e)}), 500


def send_callback_notification(customer_name, customer_email, booking_id, pickup_time):
    """Send callback confirmation email"""
    try:
        msg = MIMEMultipart()
        msg['From'] = GMAIL_EMAIL
        msg['To'] = customer_email
        msg['Subject'] = f"📞 Pickup Confirmed - ({booking_id})"
        
        body = f"""
        <html>
            <body style="font-family: Arial, sans-serif; background-color: #f5f5f5; padding: 20px;">
                <div style="background-color: white; padding: 30px; border-radius: 10px; max-width: 600px; margin: 0 auto;">
                    <h2 style="color: #667eea;">📞 Pickup Confirmed!</h2>
                    <p>Hi <strong>{customer_name}</strong>,</p>
                    <p>Your vehicle pickup is confirmed. Our agent will call you shortly.</p>
                    
                    <div style="background-color: #e8f4f8; padding: 20px; border-radius: 8px; margin: 20px 0; border-left: 4px solid #667eea;">
                        <h3 style="color: #667eea; margin-top: 0;">📅 Pickup Schedule</h3>
                        <p><strong>Time:</strong> {pickup_time}</p>
                        <p><strong>ID:</strong> {booking_id}</p>
                        <p style="color: #ff7e5f;">💬 We'll call ~15 minutes before</p>
                    </div>
                    
                    <p style="color: #666;">Keep ID & License ready!</p>
                </div>
            </body>
        </html>
        """
        
        msg.attach(MIMEText(body, 'html'))
        server = smtplib.SMTP('smtp.gmail.com', 587)
        server.starttls()
        server.login(GMAIL_EMAIL, GMAIL_APP_PASSWORD)
        server.send_message(msg)
        server.quit()
        
        print(f"✅ Callback notification sent")
        return True
    except Exception as e:
        print(f"❌ Error: {str(e)}")
        return False

# ================= END PICKUP LOCATIONS & SCHEDULING =================

# ================= VEHICLE CONDITION TRACKING =================

@app.route('/booking/<int:booking_id>/condition/checkin', methods=['POST'])
def vehicle_checkin(booking_id):
    """Record vehicle condition at pickup"""
    if 'user_id' not in session:
        return jsonify({"status": "error", "message": "Unauthorized"}), 403
    
    try:
        inspection_type = request.form.get('inspection_type', 'checkin')
        fuel_level = request.form.get('fuel_level', 'Full')
        mileage = request.form.get('mileage', 0)
        damage = request.form.get('damage', 'None')
        interior = request.form.get('interior_condition', 'Good')
        
        photo_path = None
        if 'photo' in request.files:
            photo = request.files['photo']
            if photo and photo.filename:
                upload_dir = os.path.join('static', 'uploads', 'conditions')
                os.makedirs(upload_dir, exist_ok=True)
                filename = f"{inspection_type}_{booking_id}_{int(time.time())}.jpg"
                photo_path = os.path.join(upload_dir, filename)
                photo.save(photo_path)
        
        conn = sqlite3.connect('database.db')
        c = conn.cursor()
        
        # Verify booking exists
        c.execute("SELECT id FROM bookings WHERE id = ? AND user_id = ?", (booking_id, session['user_id']))
        if not c.fetchone():
            conn.close()
            return jsonify({"status": "error", "message": "Booking not found"}), 404
        
        # Insert or update vehicle condition record
        c.execute("""
            INSERT INTO vehicle_conditions 
            (booking_id, check_type, fuel_level, mileage, scratches, interior_condition, photo_path)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (booking_id, inspection_type, fuel_level, mileage, damage, interior, photo_path))
        
        conn.commit()
        conn.close()
        
        return jsonify({
            "status": "success", 
            "message": "✅ Vehicle inspection recorded successfully!",
            "photo_uploaded": photo_path is not None
        })
    
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500


@app.route('/booking/<int:booking_id>/condition/checkout', methods=['POST'])
def vehicle_checkout(booking_id):
    """Record vehicle condition at return"""
    if 'user_id' not in session:
        return jsonify({"status": "error", "message": "Unauthorized"}), 403
    
    try:
        fuel_level = request.form.get('fuel_level', 'Full')
        mileage = request.form.get('mileage', 0)
        scratches = request.form.get('scratches', 0)
        interior = request.form.get('interior_condition', 'Good')
        notes = request.form.get('notes', '')
        
        conn = sqlite3.connect('database.db')
        c = conn.cursor()
        
        c.execute("""
            SELECT scratches, interior_condition FROM vehicle_conditions 
            WHERE booking_id = ? AND check_type = 'check-in'
        """, (booking_id,))
        
        checkin = c.fetchone()
        damage_msg = ""
        
        if checkin and int(scratches) > int(checkin[0]):
            damage_msg = f"⚠️ Additional damage: {int(scratches) - int(checkin[0])} new marks"
        
        c.execute("""
            INSERT INTO vehicle_conditions 
            (booking_id, check_type, fuel_level, mileage, scratches, interior_condition, notes, checked_by)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (booking_id, 'check-out', fuel_level, mileage, scratches, interior, notes, 'agent'))
        
        conn.commit()
        conn.close()
        
        response = "✅ Vehicle check-out completed!"
        if damage_msg:
            response += f" {damage_msg}"
        
        return jsonify({"status": "success", "message": response})
    
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

# ================= END VEHICLE CONDITION TRACKING =================

# ================= INSURANCE & ADD-ONS =================

ADDONS = {
    'gps': {'name': 'GPS Navigation Device', 'price': 200},
    'extra_driver': {'name': 'Extra Driver (24h)', 'price': 500},
    'wifi': {'name': 'WiFi Hotspot', 'price': 150},
    'infant_seat': {'name': 'Infant Car Seat', 'price': 300},
    'insurance_basic': {'name': 'Basic Insurance', 'price': 300},
    'insurance_premium': {'name': 'Premium Insurance (Zero Deductible)', 'price': 800},
    'insurance_full': {'name': 'Full Coverage (All Damages Waived)', 'price': 1500},
    'roadside': {'name': '24/7 Roadside Assistance', 'price': 400},
}

@app.route('/addons')
def get_addons():
    """Get available add-ons"""
    addon_list = []
    for key, addon in ADDONS.items():
        addon_list.append({'id': key, 'name': addon['name'], 'price': addon['price']})
    return jsonify({"status": "success", "addons": addon_list})


@app.route('/booking/<int:booking_id>/addons', methods=['POST'])
def add_booking_addons(booking_id):
    """Add insurance or services to booking"""
    if 'user_id' not in session:
        return jsonify({"status": "error", "message": "Unauthorized"}), 403
    
    try:
        # Get selected addons from form
        selected_addons = request.form.getlist('addons')
        
        if not selected_addons:
            return jsonify({"status": "error", "message": "Select at least one add-on"}), 400
        
        conn = sqlite3.connect('database.db')
        c = conn.cursor()
        
        # Verify booking exists
        c.execute("""
            SELECT id, total_price, duration, user_id 
            FROM bookings 
            WHERE id = ? AND user_id = ?
        """, (booking_id, session['user_id']))
        
        booking = c.fetchone()
        
        if not booking:
            conn.close()
            return jsonify({"status": "error", "message": "Booking not found"}), 404
        
        # Addon pricing
        addon_prices = {
            'gps': 200,
            'extra_driver': 500,
            'basic_insurance': 300,
            'premium_insurance': 600,
            'zero_deductible': 900,
            'wifi': 100,
            'infant_seat': 250,
            'roadside_assistance': 400
        }
        
        total_addon_price = 0
        added_items = []
        duration = booking[2]
        
        for addon_id in selected_addons:
            if addon_id in addon_prices:
                price = addon_prices[addon_id]
                # Multiply daily prices by duration
                if addon_id in ['gps', 'basic_insurance', 'premium_insurance', 'zero_deductible', 'wifi', 'roadside_assistance']:
                    price = price * duration
                
                c.execute("""
                    INSERT INTO booking_addons (booking_id, addon_type, addon_name, addon_price)
                    VALUES (?, ?, ?, ?)
                """, (booking_id, 'addon', addon_id, price))
                
                total_addon_price += price
                added_items.append(addon_id.replace('_', ' ').title())
        
        # Update booking total
        new_total = booking[1] + total_addon_price
        c.execute("UPDATE bookings SET total_price = ? WHERE id = ?", (new_total, booking_id))
        
        conn.commit()
        conn.close()
        
        return jsonify({
            "status": "success",
            "message": f"✅ {len(added_items)} add-on(s) added! New total: ₹{new_total}",
            "items": added_items,
            "new_total": new_total,
            "addon_cost": total_addon_price
        })
    
    except Exception as e:
        print(f"Addon error: {str(e)}")
        return jsonify({"status": "error", "message": str(e)}), 500


@app.route('/booking/<int:booking_id>/addons/view')
def view_booking_addons(booking_id):
    """View add-ons for a booking"""
    if 'user_id' not in session:
        return redirect('/login')
    
    conn = sqlite3.connect('database.db')
    c = conn.cursor()
    
    c.execute("""
        SELECT addon_name, addon_price, addon_type, quantity
        FROM booking_addons
        WHERE booking_id = ?
    """, (booking_id,))
    
    addons = c.fetchall()
    conn.close()
    
    addon_list = [
        {'name': a[0], 'price': a[1], 'type': a[2], 'qty': a[3]}
        for a in addons
    ]
    
    return jsonify({"status": "success", "addons": addon_list})

# ================= END INSURANCE & ADD-ONS =================

# ================= BOOKING MODIFICATIONS =================

@app.route('/booking/<int:booking_id>/extend', methods=['POST'])
def extend_booking(booking_id):
    """Extend booking duration"""
    if 'user_id' not in session:
        return jsonify({"status": "error", "message": "Unauthorized"}), 403
    
    try:
        extension_days = int(request.form.get('extension_days', 0))
        new_return_date = request.form.get('new_return_date')
        
        if extension_days <= 0:
            return jsonify({"status": "error", "message": "Invalid extension"}), 400
        
        conn = sqlite3.connect('database.db')
        c = conn.cursor()
        
        # Get booking and vehicle details
        c.execute("""
            SELECT b.id, b.duration, b.total_price, v.price
            FROM bookings b
            JOIN vehicles v ON b.vehicle_id = v.id
            WHERE b.id = ? AND b.user_id = ?
        """, (booking_id, session['user_id']))
        
        booking = c.fetchone()
        
        if not booking:
            conn.close()
            return jsonify({"status": "error", "message": "Booking not found"}), 404
        
        current_duration = booking[1]
        current_price = booking[2]
        price_per_day = booking[3]
        
        # Calculate extension cost
        extension_cost = extension_days * price_per_day
        new_total = current_price + extension_cost
        new_duration = current_duration + extension_days
        
        # Update booking
        c.execute("""
            UPDATE bookings
            SET duration = ?, total_price = ?, return_date = ?
            WHERE id = ?
        """, (new_duration, new_total, new_return_date, booking_id))
        
        conn.commit()
        conn.close()
        
        return jsonify({
            "status": "success",
            "message": f"✅ Booking extended by {extension_days} day(s)! New total: ₹{new_total}",
            "extension_cost": extension_cost,
            "new_total": new_total,
            "new_duration": new_duration,
            "price_per_day": price_per_day
        })
    
    except Exception as e:
        print(f"Extend error: {str(e)}")
        return jsonify({"status": "error", "message": str(e)}), 500
        
        c.execute("""
            UPDATE bookings
            SET duration = ?, total_price = ?
            WHERE id = ?
        """, (new_duration, new_total, booking_id))
        
        conn.commit()
        conn.close()
        
        return jsonify({
            "status": "success",
            "message": f"✅ Extended by {additional_days} day(s)!",
            "additional_cost": additional_cost,
            "new_total": new_total
        })
    
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500


@app.route('/booking/<int:booking_id>/cancel', methods=['POST'])
def cancel_booking(booking_id):
    """Cancel with refund based on policy"""
    if 'user_id' not in session:
        return jsonify({"status": "error", "message": "Unauthorized"}), 403
    
    try:
        reason = request.form.get('reason', 'other')
        comments = request.form.get('comments', '')
        
        conn = sqlite3.connect('database.db')
        c = conn.cursor()
        
        # Get booking details
        c.execute("""
            SELECT id, total_price, booking_date, status
            FROM bookings
            WHERE id = ? AND user_id = ?
        """, (booking_id, session['user_id']))
        
        booking = c.fetchone()
        
        if not booking:
            conn.close()
            return jsonify({"status": "error", "message": "Booking not found"}), 404
        
        if booking[3] == 'cancelled':
            conn.close()
            return jsonify({"status": "error", "message": "Already cancelled"}), 400
        
        # Calculate refund based on time elapsed
        booking_time = datetime.fromisoformat(booking[2])
        time_since_booking = datetime.now() - booking_time
        hours_since = time_since_booking.total_seconds() / 3600
        
        # Refund policy:
        # Within 24 hours: 90% refund
        # Within 7 days: 50% refund
        # After 7 days: 0% refund
        if hours_since < 24:
            refund_percent = 90
        elif hours_since < 7 * 24:
            refund_percent = 50
        else:
            refund_percent = 0
        
        refund_amount = int(booking[1] * refund_percent / 100)
        
        # Update booking status
        c.execute("""
            UPDATE bookings 
            SET status = 'cancelled', cancellation_reason = ?, cancellation_notes = ?, refund_amount = ?
            WHERE id = ?
        """, (reason, comments, refund_amount, booking_id))
        
        conn.commit()
        conn.close()
        
        return jsonify({
            "status": "success",
            "message": f"✅ Booking cancelled! Refund: ₹{refund_amount} ({refund_percent}%)",
            "refund_amount": refund_amount,
            "refund_percent": refund_percent,
            "original_amount": booking[1]
        })
    
    except Exception as e:
        print(f"Cancel error: {str(e)}")
        return jsonify({"status": "error", "message": str(e)}), 500

# ================= END BOOKING MODIFICATIONS =================

# ================= LOYALTY & REWARDS =================

@app.route('/loyalty/points')
def get_loyalty_points():
    """Get user's loyalty info"""
    if 'user_id' not in session:
        return redirect('/login')
    
    conn = sqlite3.connect('database.db')
    c = conn.cursor()
    
    c.execute("""
        SELECT points, total_spent, referral_code, tier
        FROM loyalty_points
        WHERE user_id = ?
    """, (session['user_id'],))
    
    loyalty = c.fetchone()
    conn.close()
    
    if loyalty:
        return jsonify({
            "status": "success",
            "points": loyalty[0],
            "total_spent": loyalty[1],
            "referral_code": loyalty[2],
            "tier": loyalty[3]
        })
    
    return jsonify({"status": "error", "message": "Not found"})


def add_loyalty_points(user_id, booking_total):
    """Add points after booking (1 point = ₹100 spent)"""
    try:
        points_earned = int(booking_total / 100)
        
        conn = sqlite3.connect('database.db')
        c = conn.cursor()
        
        c.execute("SELECT points, total_spent FROM loyalty_points WHERE user_id = ?", (user_id,))
        loyalty = c.fetchone()
        
        if loyalty:
            new_points = loyalty[0] + points_earned
            new_total = loyalty[1] + booking_total
            
            if new_total >= 50000:
                tier = 'platinum'
            elif new_total >= 25000:
                tier = 'gold'
            elif new_total >= 10000:
                tier = 'silver'
            else:
                tier = 'bronze'
            
            c.execute("""
                UPDATE loyalty_points
                SET points = ?, total_spent = ?, tier = ?
                WHERE user_id = ?
            """, (new_points, new_total, tier, user_id))
        else:
            c.execute("""
                INSERT INTO loyalty_points (user_id, points, total_spent, tier, referral_code)
                VALUES (?, ?, ?, 'bronze', ?)
            """, (user_id, points_earned, booking_total, f"REF{user_id}"))
        
        conn.commit()
        conn.close()
        print(f"✅ Added {points_earned} loyalty points")
        return True
    
    except Exception as e:
        print(f"❌ Error: {str(e)}")
        return False


@app.route('/loyalty/redeem', methods=['POST'])
def redeem_loyalty_points():
    """Redeem points for discount"""
    if 'user_id' not in session:
        return jsonify({"status": "error", "message": "Unauthorized"}), 403
    
    try:
        points = int(request.form.get('points'))
        discount = points
        
        conn = sqlite3.connect('database.db')
        c = conn.cursor()
        
        c.execute("SELECT points FROM loyalty_points WHERE user_id = ?", (session['user_id'],))
        loyalty = c.fetchone()
        
        if not loyalty or loyalty[0] < points:
            conn.close()
            return jsonify({"status": "error", "message": "Insufficient points"}), 400
        
        new_points = loyalty[0] - points
        c.execute("UPDATE loyalty_points SET points = ? WHERE user_id = ?", 
                 (new_points, session['user_id']))
        
        conn.commit()
        conn.close()
        
        return jsonify({
            "status": "success",
            "message": f"✅ ₹{discount} discount applied!",
            "remaining_points": new_points
        })
    
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

# ================= END LOYALTY & REWARDS =================

# ================= CUSTOMER SUPPORT =================

@app.route('/support')
def support():
    """Support page - list user's support tickets"""
    if 'user_id' not in session:
        return redirect('/login')
    
    conn = sqlite3.connect('database.db')
    c = conn.cursor()
    
    c.execute("""
        SELECT id, subject, status, priority, created_at
        FROM support_tickets
        WHERE user_id = ?
        ORDER BY created_at DESC
    """, (session['user_id'],))
    
    tickets = c.fetchall()
    conn.close()
    
    return render_template('support.html', tickets=tickets)


@app.route('/support/create', methods=['GET', 'POST'])
def create_support_ticket():
    """Create a new support ticket"""
    if 'user_id' not in session:
        return redirect('/login')
    
    if request.method == 'POST':
        subject = request.form.get('subject')
        message = request.form.get('message')
        priority = request.form.get('priority', 'medium')
        
        if not subject or not message:
            return jsonify({"status": "error", "message": "Subject and message are required"}), 400
        
        conn = sqlite3.connect('database.db')
        c = conn.cursor()
        
        c.execute("""
            INSERT INTO support_tickets (user_id, subject, message, priority, status)
            VALUES (?, ?, ?, ?, 'open')
        """, (session['user_id'], subject, message, priority))
        
        ticket_id = c.lastrowid
        conn.commit()
        conn.close()
        
        return jsonify({"status": "success", "message": "✅ Support ticket created!", "ticket_id": ticket_id})
    
    return render_template('create_support.html')


@app.route('/support/ticket/<int:ticket_id>')
def view_support_ticket(ticket_id):
    """View a specific support ticket and its replies"""
    if 'user_id' not in session:
        return redirect('/login')
    
    conn = sqlite3.connect('database.db')
    c = conn.cursor()
    
    # Get ticket
    c.execute("""
        SELECT id, user_id, subject, message, status, priority, created_at
        FROM support_tickets
        WHERE id = ?
    """, (ticket_id,))
    
    ticket = c.fetchone()
    
    if not ticket or (ticket[1] != session['user_id']):
        conn.close()
        return "Unauthorized", 403
    
    # Get replies
    c.execute("""
        SELECT sr.id, sr.reply_text, sr.created_at, u.username
        FROM support_replies sr
        JOIN users u ON sr.user_id = u.id
        WHERE sr.ticket_id = ?
        ORDER BY sr.created_at ASC
    """, (ticket_id,))
    
    replies = c.fetchall()
    conn.close()
    
    return render_template('view_support_ticket.html', ticket=ticket, replies=replies)


@app.route('/support/ticket/<int:ticket_id>/reply', methods=['POST'])
def reply_support_ticket(ticket_id):
    """Reply to a support ticket"""
    if 'user_id' not in session:
        return jsonify({"status": "error", "message": "Unauthorized"}), 403
    
    reply_text = request.form.get('reply_text')
    
    if not reply_text:
        return jsonify({"status": "error", "message": "Reply cannot be empty"}), 400
    
    conn = sqlite3.connect('database.db')
    c = conn.cursor()
    
    # Verify ticket belongs to user
    c.execute("SELECT user_id FROM support_tickets WHERE id = ?", (ticket_id,))
    ticket = c.fetchone()
    
    if not ticket or ticket[0] != session['user_id']:
        conn.close()
        return jsonify({"status": "error", "message": "Unauthorized"}), 403
    
    # Add reply
    c.execute("""
        INSERT INTO support_replies (ticket_id, user_id, reply_text)
        VALUES (?, ?, ?)
    """, (ticket_id, session['user_id'], reply_text))
    
    # Update ticket timestamp
    c.execute("UPDATE support_tickets SET updated_at = CURRENT_TIMESTAMP WHERE id = ?", (ticket_id,))
    
    conn.commit()
    conn.close()
    
    return jsonify({"status": "success", "message": "✅ Reply added!"})


@app.route('/support/admin')
def support_admin():
    """Admin support dashboard"""
    conn = sqlite3.connect('database.db')
    c = conn.cursor()
    
    # Get all support tickets
    c.execute("""
        SELECT st.id, st.subject, st.status, st.priority, st.created_at, u.username
        FROM support_tickets st
        JOIN users u ON st.user_id = u.id
        ORDER BY st.status ASC, st.priority DESC, st.created_at DESC
    """)
    
    tickets = c.fetchall()
    
    # Get statistics
    c.execute("SELECT COUNT(*) FROM support_tickets WHERE status = 'open'")
    open_count = c.fetchone()[0]
    
    c.execute("SELECT COUNT(*) FROM support_tickets WHERE status = 'closed'")
    closed_count = c.fetchone()[0]
    
    c.execute("SELECT COUNT(*) FROM support_tickets WHERE priority = 'high'")
    high_priority = c.fetchone()[0]
    
    conn.close()
    
    stats = {
        'open': open_count,
        'closed': closed_count,
        'high_priority': high_priority
    }
    
    return render_template('support_admin.html', tickets=tickets, stats=stats)


@app.route('/support/admin/ticket/<int:ticket_id>')
def admin_view_support_ticket(ticket_id):
    """Admin view of support ticket"""
    conn = sqlite3.connect('database.db')
    c = conn.cursor()
    
    # Get ticket
    c.execute("""
        SELECT st.id, st.user_id, st.subject, st.message, st.status, st.priority, st.created_at, u.username, u.email
        FROM support_tickets st
        JOIN users u ON st.user_id = u.id
        WHERE st.id = ?
    """, (ticket_id,))
    
    ticket = c.fetchone()
    
    if not ticket:
        conn.close()
        return "Ticket not found", 404
    
    # Get replies
    c.execute("""
        SELECT sr.id, sr.reply_text, sr.created_at, u.username
        FROM support_replies sr
        JOIN users u ON sr.user_id = u.id
        WHERE sr.ticket_id = ?
        ORDER BY sr.created_at ASC
    """, (ticket_id,))
    
    replies = c.fetchall()
    conn.close()
    
    return render_template('admin_view_support_ticket.html', ticket=ticket, replies=replies)


@app.route('/support/admin/ticket/<int:ticket_id>/reply', methods=['POST'])
def admin_reply_support_ticket(ticket_id):
    """Admin reply to support ticket"""
    reply_text = request.form.get('reply_text')
    
    if not reply_text:
        return jsonify({"status": "error", "message": "Reply cannot be empty"}), 400
    
    conn = sqlite3.connect('database.db')
    c = conn.cursor()
    
    # Get ticket details including customer email
    c.execute("""
        SELECT st.subject, st.user_id, u.username, u.email
        FROM support_tickets st
        JOIN users u ON st.user_id = u.id
        WHERE st.id = ?
    """, (ticket_id,))
    
    ticket_info = c.fetchone()
    
    # Add reply as admin (user_id = 1, assuming admin is user_id 1)
    c.execute("""
        INSERT INTO support_replies (ticket_id, user_id, reply_text)
        VALUES (?, ?, ?)
    """, (ticket_id, 1, reply_text))  # Assume admin user_id is 1
    
    # Update ticket timestamp
    c.execute("UPDATE support_tickets SET updated_at = CURRENT_TIMESTAMP WHERE id = ?", (ticket_id,))
    
    conn.commit()
    conn.close()
    
    # Send email notification to customer (non-blocking)
    if ticket_info:
        subject, user_id, username, user_email = ticket_info
        send_support_reply_email(user_email, username, subject, reply_text, ticket_id)
    
    return jsonify({"status": "success", "message": "✅ Reply added!"})


@app.route('/support/admin/ticket/<int:ticket_id>/close', methods=['POST'])
def close_support_ticket(ticket_id):
    """Close a support ticket"""
    conn = sqlite3.connect('database.db')
    c = conn.cursor()
    
    c.execute("""
        UPDATE support_tickets
        SET status = 'closed', updated_at = CURRENT_TIMESTAMP
        WHERE id = ?
    """, (ticket_id,))
    
    conn.commit()
    conn.close()
    
    return jsonify({"status": "success", "message": "✅ Ticket closed!"})


@app.route('/support/admin/ticket/<int:ticket_id>/reopen', methods=['POST'])
def reopen_support_ticket(ticket_id):
    """Reopen a support ticket"""
    conn = sqlite3.connect('database.db')
    c = conn.cursor()
    
    c.execute("""
        UPDATE support_tickets
        SET status = 'open', updated_at = CURRENT_TIMESTAMP
        WHERE id = ?
    """, (ticket_id,))
    
    conn.commit()
    conn.close()
    
    return jsonify({"status": "success", "message": "✅ Ticket reopened!"})


@app.route('/support/admin/ticket/<int:ticket_id>/priority', methods=['POST'])
def update_ticket_priority(ticket_id):
    """Update ticket priority"""
    priority = request.form.get('priority')
    
    if priority not in ['low', 'medium', 'high']:
        return jsonify({"status": "error", "message": "Invalid priority"}), 400
    
    conn = sqlite3.connect('database.db')
    c = conn.cursor()
    
    c.execute("""
        UPDATE support_tickets
        SET priority = ?, updated_at = CURRENT_TIMESTAMP
        WHERE id = ?
    """, (priority, ticket_id))
    
    conn.commit()
    conn.close()
    
    return jsonify({"status": "success", "message": f"✅ Priority updated to {priority}!"})

# ================= END CUSTOMER SUPPORT =================

# --------- RECEIPT GENERATION ---------
@app.route('/booking/receipt/<int:booking_id>')
def generate_receipt(booking_id):
    """Generate PDF receipt for a booking"""
    if 'user_id' not in session:
        return redirect('/login')
    
    try:
        conn = sqlite3.connect('database.db')
        c = conn.cursor()
        
        # Get booking details
        c.execute("""
            SELECT b.id, b.name, b.email, b.mobile, b.duration, b.total_price, 
                   b.created_at, b.status, v.name as vehicle_name, v.price as vehicle_price
            FROM bookings b
            JOIN vehicles v ON b.vehicle_id = v.id
            WHERE b.id = ? AND b.user_id = ?
        """, (booking_id, session['user_id']))
        
        booking = c.fetchone()
        if not booking:
            conn.close()
            return jsonify({"status": "error", "message": "Booking not found"}), 404

        # Get latest pickup schedule, if any
        c.execute("""
            SELECT ps.pickup_datetime, ps.return_datetime, pl.name, pl.address, ps.agent_name, ps.agent_phone
            FROM pickup_schedules ps
            LEFT JOIN pickup_locations pl ON ps.pickup_location_id = pl.id
            WHERE ps.booking_id = ?
            ORDER BY ps.id DESC
            LIMIT 1
        """, (booking_id,))
        pickup_schedule = c.fetchone()

        # Get payment status, if any
        c.execute("""
            SELECT status, amount
            FROM payments
            WHERE booking_id = ?
            ORDER BY id DESC
            LIMIT 1
        """, (booking_id,))
        payment = c.fetchone()

        conn.close()
        
        # Create PDF
        pdf_buffer = BytesIO()
        doc = SimpleDocTemplate(pdf_buffer, pagesize=letter, topMargin=0.5*inch, bottomMargin=0.5*inch)
        elements = []
        styles = getSampleStyleSheet()
        
        # Custom styles
        title_style = ParagraphStyle(
            'CustomTitle',
            parent=styles['Heading1'],
            fontSize=24,
            textColor=colors.HexColor('#667eea'),
            spaceAfter=30,
            alignment=1,
            fontName='Helvetica-Bold'
        )
        
        heading_style = ParagraphStyle(
            'CustomHeading',
            parent=styles['Heading2'],
            fontSize=12,
            textColor=colors.HexColor('#667eea'),
            spaceAfter=10,
            fontName='Helvetica-Bold'
        )
        
        normal_style = ParagraphStyle(
            'Normal',
            parent=styles['Normal'],
            fontSize=10,
            spaceAfter=6
        )
        
        # Title
        elements.append(Paragraph("🎉 BOOKING RECEIPT", title_style))
        elements.append(Spacer(1, 0.3*inch))
        
        # Receipt number and date
        receipt_number = f"BKG-{booking[0]:06d}"
        receipt_info = f"Receipt #: {receipt_number} | Date: {booking[6][:10]} | Status: {booking[7].capitalize()}"
        elements.append(Paragraph(receipt_info, normal_style))
        elements.append(Spacer(1, 0.2*inch))
        
        # Passenger Information
        elements.append(Paragraph("PASSENGER INFORMATION", heading_style))
        passenger_data = [
            ['Field', 'Details'],
            ['Name', booking[1]],
            ['Email', booking[2]],
            ['Mobile', booking[3]],
        ]
        passenger_table = Table(passenger_data, colWidths=[1.5*inch, 3.5*inch])
        passenger_table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (0, -1), colors.HexColor('#667eea')),
            ('TEXTCOLOR', (0, 0), (0, -1), colors.whitesmoke),
            ('ALIGN', (0, 0), (-1, -1), 'LEFT'),
            ('FONTNAME', (0, 0), (0, -1), 'Helvetica-Bold'),
            ('FONTSIZE', (0, 0), (-1, -1), 9),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
            ('TOPPADDING', (0, 0), (-1, -1), 8),
            ('GRID', (0, 0), (-1, -1), 1, colors.grey),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#f5f5f5')])
        ]))
        elements.append(passenger_table)
        elements.append(Spacer(1, 0.2*inch))
        
        pickup_location = 'Not scheduled'
        pickup_address = ''
        pickup_date = 'N/A'
        return_date = 'N/A'
        agent_info = 'N/A'
        if pickup_schedule:
            pickup_dt = pickup_schedule[0] or ''
            return_dt = pickup_schedule[1] or ''
            warehouse_name = pickup_schedule[2] or 'Unknown location'
            warehouse_address = pickup_schedule[3] or ''
            agent_name = pickup_schedule[4] or ''
            agent_phone = pickup_schedule[5] or ''
            pickup_location = f"{warehouse_name}"
            pickup_address = warehouse_address
            pickup_date = pickup_dt if pickup_dt else 'N/A'
            return_date = return_dt if return_dt else 'N/A'
            agent_info = f"{agent_name} / {agent_phone}" if agent_name or agent_phone else 'N/A'

        payment_status = payment[0] if payment else 'unpaid'
        payment_amount = f"₹{int(payment[1] / 100)}" if payment and payment[1] is not None else 'N/A'

        # Booking Information
        elements.append(Paragraph("BOOKING DETAILS", heading_style))
        booking_data = [
            ['Field', 'Details'],
            ['Vehicle', booking[8]],
            ['Duration', f"{booking[4]} day(s)"],
            ['Price per Day', f"₹{booking[9]}"],
            ['Total Amount', f"₹{booking[5]}"],
            ['Payment Status', payment_status.capitalize()],
            ['Payment Amount', payment_amount],
            ['Pickup Location', pickup_location],
            ['Pickup Address', pickup_address],
            ['Pickup DateTime', pickup_date],
            ['Return DateTime', return_date],
            ['Agent', agent_info],
        ]
        booking_table = Table(booking_data, colWidths=[1.5*inch, 3.5*inch])
        booking_table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (0, -1), colors.HexColor('#667eea')),
            ('TEXTCOLOR', (0, 0), (0, -1), colors.whitesmoke),
            ('ALIGN', (0, 0), (-1, -1), 'LEFT'),
            ('FONTNAME', (0, 0), (0, -1), 'Helvetica-Bold'),
            ('FONTSIZE', (0, 0), (-1, -1), 9),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
            ('TOPPADDING', (0, 0), (-1, -1), 8),
            ('GRID', (0, 0), (-1, -1), 1, colors.grey),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#f5f5f5')])
        ]))
        elements.append(booking_table)
        elements.append(Spacer(1, 0.3*inch))
        
        # Total section
        total_style = ParagraphStyle(
            'TotalStyle',
            parent=styles['Normal'],
            fontSize=14,
            fontName='Helvetica-Bold',
            textColor=colors.HexColor('#667eea'),
            alignment=2
        )
        elements.append(Paragraph(f"Total Amount: ₹{booking[5]}", total_style))
        elements.append(Spacer(1, 0.3*inch))
        
        # Footer
        footer_style = ParagraphStyle(
            'FooterStyle',
            parent=styles['Normal'],
            fontSize=9,
            textColor=colors.grey,
            alignment=1
        )
        elements.append(Spacer(1, 0.2*inch))
        elements.append(Paragraph("Thank you for booking with us! 🚗", footer_style))
        elements.append(Paragraph("For support, contact us at support@vehiclerental.com", footer_style))
        
        # Build PDF
        doc.build(elements)
        pdf_buffer.seek(0)
        
        return send_file(
            pdf_buffer,
            mimetype='application/pdf',
            as_attachment=True,
            download_name=f'receipt_{booking_id}.pdf'
        )
    
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

# ================= END RECEIPT GENERATION =================

# ---------------- RUN ----------------
if __name__ == '__main__':
    # app.run(debug=True)
    app.run(host='0.0.0.0', debug=True)

