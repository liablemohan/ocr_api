from pdf2image import convert_from_path
import os
from tqdm import tqdm
from PyPDF2 import PdfReader  # To count pages

def pdf_to_png_safe(pdf_path, output_folder):
    if not os.path.exists(output_folder):
        os.makedirs(output_folder)

    # Count number of pages using PyPDF2
    reader = PdfReader(pdf_path)
    total_pages = len(reader.pages)

    for i in tqdm(range(total_pages), desc="Processing pages"):
        images = convert_from_path(pdf_path, first_page=i+1, last_page=i+1)
        image = images[0]  # Only one image will be in the list
        image.save(os.path.join(output_folder, f"page_{i + 1}.png"), 'PNG')

# Example usage
pdf_path = 'Astanga-Hrdaya.pdf'
output_folder = 'images'
pdf_to_png_safe(pdf_path, output_folder)
