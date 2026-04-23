#!/usr/bin/env python3
"""
Gmail SMTP Connection Test
This script tests if your Gmail credentials work
"""

import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart

# UPDATE THESE WITH YOUR CREDENTIALS
GMAIL_EMAIL = "kabdulazad786@gmail.com"
GMAIL_APP_PASSWORD = "xdhwkyourrrptiwf"  # NO SPACES!
TEST_EMAIL = "kalluriabdulazad04@gmail.com"

print("="*60)
print("Gmail SMTP Connection Test")
print("="*60)
print(f"From: {GMAIL_EMAIL}")
print(f"To: {TEST_EMAIL}")
print(f"Password Length: {len(GMAIL_APP_PASSWORD)} chars (should be 16)")
print("="*60 + "\n")

try:
    print("[1] Connecting to Gmail SMTP server...")
    server = smtplib.SMTP('smtp.gmail.com', 587)
    server.set_debuglevel(1)  # Show detailed connection info
    print("✅ Connected!\n")
    
    print("[2] Starting TLS encryption...")
    server.starttls()
    print("✅ TLS started!\n")
    
    print("[3] Logging in...")
    server.login(GMAIL_EMAIL, GMAIL_APP_PASSWORD)
    print("✅ Login successful!\n")
    
    print("[4] Sending test email...")
    msg = MIMEMultipart()
    msg['From'] = GMAIL_EMAIL
    msg['To'] = TEST_EMAIL
    msg['Subject'] = "Test Email - OTP System"
    msg.attach(MIMEText("If you see this, Gmail is working correctly!", 'plain'))
    
    server.send_message(msg)
    print("✅ Email sent successfully!\n")
    
    server.quit()
    print("="*60)
    print("SUCCESS! Your Gmail credentials are working! 🎉")
    print("="*60)
    
except smtplib.SMTPAuthenticationError as e:
    print(f"\n❌ LOGIN FAILED: {e}")
    print("\nFIX OPTIONS:")
    print("1. Go to https://myaccount.google.com/security")
    print("2. Enable 2-Step Verification if not already on")
    print("3. Go to https://myaccount.google.com/apppasswords")
    print("4. DELETE the old app password and create a NEW one")
    print("5. Copy the EXACT 16-character password (no spaces)")
    print("6. Update GMAIL_APP_PASSWORD in this script")
    print("7. Run this script again")
    
except Exception as e:
    print(f"\n❌ ERROR: {e}")
    print(f"Type: {type(e).__name__}")
