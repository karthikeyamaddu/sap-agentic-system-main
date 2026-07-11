import os
import smtplib
from email.message import EmailMessage

# Attempt to load .env variables if python-dotenv is installed
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    print("Warning: 'python-dotenv' package is not installed. The .env file will not be loaded automatically.")
    print("Please run: pip install python-dotenv")

# ==========================================
# EDIT THIS VARIABLE BEFORE RUNNING THE SCRIPT
# ==========================================
RECIPIENT_EMAIL = "karthikeyamaddu@gmail.com"

def main():
    print("Loading configuration...")
    
    host = os.environ.get("SMTP_HOST", "smtp.gmail.com")
    try:
        port = int(os.environ.get("SMTP_PORT", "587"))
    except (TypeError, ValueError):
        port = 587
        
    username = os.environ.get("SMTP_USERNAME")
    password = os.environ.get("SMTP_PASSWORD")

    if not username or not password:
        print("Error: SMTP_USERNAME and/or SMTP_PASSWORD environment variables are not set.")
        print("Please check your .env file or environment variables.")
        return
    
    use_tls_str = str(os.environ.get("SMTP_USE_TLS", "True")).lower()
    use_tls = use_tls_str in ("true", "1", "yes", "t")

    msg = EmailMessage()
    msg.set_content("""Hello!

This email confirms that Gmail SMTP integration is working successfully.

Sent from the Enterprise SAP AI Copilot.""")
    msg["Subject"] = "Enterprise SAP Copilot SMTP Test"
    msg["From"] = username
    msg["To"] = RECIPIENT_EMAIL

    try:
        print("Connecting...")
        server = smtplib.SMTP(host, port)
        print("Connected.")

        if use_tls:
            print("Starting TLS...")
            server.starttls()

        print("Logging in...")
        server.login(username, password)
        print("Logged in successfully.")

        print("Sending email...")
        server.send_message(msg)
        print("Email sent successfully.")

        server.quit()

    except Exception as e:
        print(f"An error occurred: {e}")
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    main()
