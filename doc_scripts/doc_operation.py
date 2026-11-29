import os
import fitz

input_path = "uploads/PostGraduation.pdf"
output_filename = "compressed_PostGraduation.pdf"
output_path = os.path.join("uploads", output_filename)

original_size = os.path.getsize(input_path)

doc = fitz.open(input_path)
for page in doc:
    # Iterate through images and re-compress them with lower quality
    image_list = page.get_images(full=True)
    for img_index, img in enumerate(image_list):
        xref = img[0]
        base_image = doc.extract_image(xref)
        image_bytes = base_image["image"]
        image_ext = base_image["ext"]
        
        # We can load it with fitz.Pixmap and save as jpeg with lower quality if large
        pix = fitz.Pixmap(doc, xref)
        if pix.n > 4:
            pix = fitz.Pixmap(fitz.csRGB, pix)
        # compress to jpeg bytes
        compressed_bytes = pix.tobytes("jpeg", jpg_quality=30)
        doc.update_stream(xref, compressed_bytes)

doc.save(output_path, garbage=4, deflate=True, clean=True)
doc.close()

compressed_size = os.path.getsize(output_path)
saved_pct = (1 - compressed_size / original_size) * 100 if original_size > 0 else 0

print(f"Original size: {original_size / 1024:.2f} KB")
printf = lambda *args, **kwargs: print(*args, **kwargs)
print(f"Compressed size: {compressed_size / 1024:.2f} KB")
print(f"Saved: {saved_pct:.2f}%")
print(f"SAVED: {output_path}")
