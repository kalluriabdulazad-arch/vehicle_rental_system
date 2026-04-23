"""
Vehicle Image Generator
Creates placeholder images for all vehicle models
"""

from PIL import Image, ImageDraw, ImageFont
from pathlib import Path

# Create images directory if it doesn't exist
image_dir = Path("static/images")
image_dir.mkdir(parents=True, exist_ok=True)

# Vehicle colors and emoji
vehicles = {
    # Cars
    "car.jpg": {"emoji": "🚗", "color": "#FF6B6B", "label": "Car"},
    "swift.jpg": {"emoji": "🚗", "color": "#4ECDC4", "label": "Swift"},
    "innova.jpg": {"emoji": "🚙", "color": "#45B7D1", "label": "Innova"},
    "fortuner.jpg": {"emoji": "🚙", "color": "#2A9D8F", "label": "Fortuner"},
    
    # Bikes
    "bike.jpg": {"emoji": "🏍️", "color": "#F77F00", "label": "Bike"},
    "royal_enfield.jpg": {"emoji": "🏍️", "color": "#D62828", "label": "Royal Enfield"},
    "honda_cb350.jpg": {"emoji": "🏍️", "color": "#F4A261", "label": "Honda CB350"},
    "bajaj_dominar.jpg": {"emoji": "🏍️", "color": "#E76F51", "label": "Bajaj Dominar"},
    
    # Scooters
    "scooter.jpg": {"emoji": "🛵", "color": "#95B8D1", "label": "Scooter"},
    "activa.jpg": {"emoji": "🛵", "color": "#6A994E", "label": "Activa"},
    "jupiter.jpg": {"emoji": "🛵", "color": "#BC4749", "label": "Jupiter"},
    "access_125.jpg": {"emoji": "🛵", "color": "#2E8B57", "label": "Access 125"},
}

def create_placeholder_image(filename, emoji, color, label):
    """Create a placeholder image with emoji and vehicle name"""
    try:
        width, height = 400, 300
        
        # Create image with gradient effect
        image = Image.new("RGB", (width, height), color)
        draw = ImageDraw.Draw(image)
        
        # Add a subtle pattern
        for i in range(0, width, 40):
            draw.line([(i, 0), (i, height)], fill=(255, 255, 255, 50), width=1)
        
        # Add text with vehicle name
        text = f"{emoji}\n{label}"
        
        # Try to use a larger font, fall back to default if not available
        try:
            font = ImageFont.truetype("arial.ttf", 40)
            small_font = ImageFont.truetype("arial.ttf", 24)
        except:
            font = ImageFont.load_default()
            small_font = ImageFont.load_default()
        
        # Calculate text position
        bbox = draw.textbbox((0, 0), text, font=font)
        text_width = bbox[2] - bbox[0]
        text_height = bbox[3] - bbox[1]
        
        x = (width - text_width) // 2
        y = (height - text_height) // 2
        
        # Draw text with white color
        draw.text((x, y), text, fill="white", font=font, align="center")
        
        # Save image
        filepath = image_dir / filename
        image.save(filepath)
        print(f"✓ Created: {filename}")
        return True
        
    except Exception as e:
        print(f"✗ Failed to create {filename}: {str(e)}")
        return False

# Generate all images
print("\n" + "="*60)
print("🚗 Vehicle Rental System - Image Generator")
print("="*60 + "\n")

successful = 0
failed = 0

for filename, details in vehicles.items():
    filepath = image_dir / filename
    
    # Skip if image already exists  
    if filepath.exists():
        print(f"⏭️  Skipping: {filename} (already exists)")
        continue
    
    if create_placeholder_image(filename, details["emoji"], details["color"], details["label"]):
        successful += 1
    else:
        failed += 1

print("\n" + "="*60)
print(f"✓ Created: {successful} images")
if failed > 0:
    print(f"✗ Failed: {failed} images")
print("="*60 + "\n")

print("✅ All vehicle images are ready!")
print("📝 Note: These are placeholder images. You can replace them with real photos.")
print("   Just add images to: static/images/")
print("   Filenames: car.jpg, swift.jpg, innova.jpg, etc.")
