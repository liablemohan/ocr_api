"""
Selenium-based OCR batch processor for sanskritdictionary.com
Chrome version with batch saving and improved resume capability

Prerequisites:
    pip install selenium webdriver-manager
"""

import os
import re
import time
import glob
import shutil
import random
import json
from pathlib import Path
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import WebDriverException, TimeoutException

# ─── Configuration ────────────────────────────────────────────────
BASE_URL      = "https://ocr.sanskritdictionary.com/"
WAIT_TIMEOUT  = 150     # seconds to wait for OCR result
MIN_DELAY     = 30      # minimum delay between pages
MAX_DELAY     = 45      # maximum delay between pages
MAX_RETRIES   = 5       # retries per page
HEADLESS      = False   # Set True to hide browser window
BATCH_SAVE    = 10      # Save batch output every N pages

# ─── Paths ────────────────────────────────────────────────────────
CWD        = os.getcwd()
IMAGE_DIR  = os.path.join(CWD, "images")
OUTPUT_DIR = os.path.join(CWD, "results")
FAILED_DIR = os.path.join(CWD, "failed")
PROGRESS_FILE = os.path.join(OUTPUT_DIR, "progress.json")

# Validate and create directories
if not os.path.isdir(IMAGE_DIR):
    print(f"❌ Error: Image directory not found: {IMAGE_DIR}")
    exit(1)

for d in (OUTPUT_DIR, FAILED_DIR):
    os.makedirs(d, exist_ok=True)

# ─── Helper functions ─────────────────────────────────────────────
def page_number(path):
    """Extract page number from filename"""
    m = re.search(r"page[_\s-]?(\d+)", os.path.basename(path), re.IGNORECASE)
    return int(m.group(1)) if m else 0

def load_progress():
    """Load progress data from JSON file"""
    if os.path.exists(PROGRESS_FILE):
        try:
            with open(PROGRESS_FILE, 'r') as f:
                data = json.load(f)
                return {
                    'completed': set(data.get('completed', [])),
                    'failed': set(data.get('failed', [])),
                    'last_saved': data.get('last_saved', 0),
                    'batch_count': data.get('batch_count', 0)
                }
        except:
            return {'completed': set(), 'failed': set(), 'last_saved': 0, 'batch_count': 0}
    return {'completed': set(), 'failed': set(), 'last_saved': 0, 'batch_count': 0}

def save_progress(progress_data):
    """Save complete progress data to JSON file"""
    data = {
        'completed': sorted(list(progress_data['completed'])),
        'failed': sorted(list(progress_data['failed'])),
        'last_saved': progress_data['last_saved'],
        'batch_count': progress_data['batch_count']
    }
    with open(PROGRESS_FILE, 'w') as f:
        json.dump(data, f, indent=2)

def save_batch_output(combined_pages, batch_num):
    """Save batch output to a separate file"""
    if not combined_pages:
        return
    
    batch_file = os.path.join(OUTPUT_DIR, f"batch_{batch_num:03d}.txt")
    combined_pages.sort(key=lambda x: x[0])
    
    with open(batch_file, "w", encoding="utf-8") as out:
        for pg, text in combined_pages:
            out.write(f"{'='*60}\n")
            out.write(f"Page {pg}\n")
            out.write(f"{'='*60}\n")
            out.write(f"{text}\n\n")
    
    print(f"  💾 Batch {batch_num} saved: {batch_file}")
    return batch_file

# ─── Setup Chrome driver ──────────────────────────────────────────
def setup_driver():
    """Initialize Chrome WebDriver with network monitoring"""
    
    print("🌐 Initializing Chrome with network monitoring...")
    
    try:
        from selenium.webdriver.chrome.service import Service as ChromeService
        from selenium.webdriver.chrome.options import Options as ChromeOptions
        from webdriver_manager.chrome import ChromeDriverManager
        
        chrome_options = ChromeOptions()
        if HEADLESS:
            chrome_options.add_argument("--headless=new")
        
        # Disable unnecessary features for better performance
        chrome_options.add_argument("--disable-gpu")
        chrome_options.add_argument("--no-sandbox")
        chrome_options.add_argument("--disable-dev-shm-usage")
        chrome_options.add_argument("--disable-blink-features=AutomationControlled")
        
        # Enable performance logging
        chrome_options.set_capability('goog:loggingPrefs', {'performance': 'ALL'})
        
        service = ChromeService(ChromeDriverManager().install())
        driver = webdriver.Chrome(service=service, options=chrome_options)
        print("✅ Chrome initialized successfully!")
        return driver
        
    except Exception as e:
        print(f"❌ Could not initialize Chrome: {e}")
        print("\n💡 Install Chrome: sudo apt install google-chrome-stable")
        exit(1)

def wait_for_network_idle(driver, timeout=10):
    """Wait for network activity to settle"""
    print("  🌐 Waiting for network activity to complete...")
    
    try:
        WebDriverWait(driver, timeout).until(
            lambda d: d.execute_script("return document.readyState") == "complete"
        )
        
        # Additional wait for any AJAX requests
        time.sleep(2)
        
        # Check if jQuery is active (if available)
        try:
            jquery_active = driver.execute_script("return typeof jQuery != 'undefined' && jQuery.active == 0")
            if not jquery_active:
                time.sleep(2)
        except:
            pass
            
        print("  ✅ Network activity settled")
        return True
    except:
        print("  ⚠️ Network wait timeout")
        return False

# ─── OCR function ─────────────────────────────────────────────────
def ocr_image(driver, image_path, page_no, attempt=1):
    """
    Upload image, wait for network activity, and extract OCR text from iframe
    Returns: (success: bool, text: str)
    """
    try:
        fname = os.path.basename(image_path)
        print(f"  📤 Uploading {fname} (attempt {attempt})...")
        
        # Reload page for fresh start
        print("  🔄 Reloading page...")
        driver.get(BASE_URL)
        time.sleep(3)
        
        wait = WebDriverWait(driver, 15)
        
        # Find the file input with ID "pictureFile"
        try:
            file_input = wait.until(
                EC.presence_of_element_located((By.ID, "pictureFile"))
            )
        except:
            print("  ⚠️ Could not find file upload input (#pictureFile)")
            return False, ""
        
        # Upload file - this triggers automatic processing
        abs_path = str(Path(image_path).absolute())
        print(f"  📂 Sending file: {abs_path}")
        file_input.send_keys(abs_path)
        
        # Wait a moment for upload to initiate
        time.sleep(3)
        
        print(f"  ⏳ Waiting for OCR processing (max {WAIT_TIMEOUT}s)...")
        
        # Wait for network activity to complete
        start_time = time.time()
        
        # Give initial time for processing to start
        time.sleep(5)
        
        # Monitor for iframe appearance with extended timeout
        try:
            wait_long = WebDriverWait(driver, WAIT_TIMEOUT)
            
            print("  🔍 Waiting for result iframe to appear...")
            iframe = wait_long.until(
                EC.presence_of_element_located((By.ID, "tinymcetext_ifr"))
            )
            print("  ✅ Result iframe detected!")
            
            # Wait for network to settle after iframe appears
            time.sleep(3)
            wait_for_network_idle(driver, timeout=10)
            
            # Additional wait to ensure content is fully loaded
            time.sleep(5)
            
            # Switch to the iframe context
            print("  🔍 Switching to iframe context...")
            driver.switch_to.frame(iframe)
            
            # Wait for body with id="tinymce" to be present
            try:
                print("  🔍 Looking for body#tinymce...")
                body = WebDriverWait(driver, 10).until(
                    EC.presence_of_element_located((By.ID, "tinymce"))
                )
                print("  ✅ Found body#tinymce")
                
                # Wait a bit more for content to populate
                time.sleep(2)
                
                # Get all paragraphs inside the body
                paragraphs = body.find_elements(By.TAG_NAME, "p")
                
                if paragraphs:
                    print(f"  📝 Found {len(paragraphs)} paragraph(s)")
                    result_text = "\n\n".join(p.text for p in paragraphs if p.text.strip())
                else:
                    # Fallback: get text directly from body
                    print("  📝 No paragraphs found, getting text from body")
                    result_text = body.text.strip()
                    
            except Exception as e:
                print(f"  ⚠️ Error reading from body#tinymce: {e}")
                # Try alternative: get any body tag
                try:
                    body = driver.find_element(By.TAG_NAME, "body")
                    result_text = body.text.strip()
                except:
                    result_text = ""
            
            # Switch back to main content
            driver.switch_to.default_content()
            
            elapsed = time.time() - start_time
            print(f"  ⏱️ Processing completed in {elapsed:.1f}s")
            
        except TimeoutException:
            elapsed = time.time() - start_time
            print(f"  ⏱️ Timeout after {elapsed:.1f}s waiting for result iframe")
            driver.switch_to.default_content()
            return False, ""
        except Exception as e:
            print(f"  ❌ Error accessing iframe: {e}")
            driver.switch_to.default_content()
            return False, ""
        
        # Validate result
        if not result_text:
            print("  ❌ No text extracted")
            return False, ""
        
        if len(result_text) < 5:
            print(f"  ⚠️ Very short result ({len(result_text)} chars): '{result_text}'")
            return False, ""
        
        # Check for common failure messages
        lower_text = result_text.lower()
        if any(msg in lower_text for msg in ["recognition failed", "error occurred", "could not process"]):
            print(f"  ❌ Recognition failed (server response)")
            return False, ""
        
        print(f"  ✅ Extracted {len(result_text)} characters")
        
        # Show first 100 chars as preview
        preview = result_text[:100].replace('\n', ' ')
        if len(result_text) > 100:
            preview += "..."
        print(f"  📝 Preview: {preview}")
        
        return True, result_text
        
    except Exception as e:
        print(f"  ❌ Error: {e}")
        import traceback
        traceback.print_exc()
        return False, ""

# ─── Main processing ──────────────────────────────────────────────
def main():
    # Load files
    pattern = os.path.join(IMAGE_DIR, "page_*.*")
    all_files = sorted(glob.glob(pattern), key=page_number)
    
    if not all_files:
        print(f"❌ No files matching 'page_*.*' in {IMAGE_DIR}")
        return
    
    # Load progress
    progress_data = load_progress()
    completed = progress_data['completed']
    failed = progress_data['failed']
    batch_count = progress_data['batch_count']
    
    files = [f for f in all_files if page_number(f) not in completed]
    
    if not files:
        print(f"✅ All {len(all_files)} pages already processed!")
        print(f"   Delete {PROGRESS_FILE} to restart")
        return
    
    print(f"📄 Total files: {len(all_files)}")
    print(f"✅ Already completed: {len(completed)}")
    print(f"❌ Previously failed: {len(failed)}")
    print(f"⏳ Remaining: {len(files)}")
    print(f"📦 Current batch: {batch_count + 1}")
    print(f"🌐 Starting browser...\n")
    
    # Initialize driver
    driver = setup_driver()
    
    current_batch_pages = []
    session_pages = []
    session_failed = []
    
    try:
        for idx, path in enumerate(files, 1):
            fname = os.path.basename(path)
            pg = page_number(path)
            
            print(f"\n{'='*60}")
            print(f"[{idx}/{len(files)}] ⏳ Processing page {pg} ({fname})...")
            print(f"{'='*60}")
            
            # Check file size
            file_size = os.path.getsize(path)
            if file_size > 10 * 1024 * 1024:
                print(f"  ⚠️ File too large ({file_size/1024/1024:.1f}MB)")
                session_failed.append((pg, fname))
                failed.add(pg)
                continue
            
            # Retry loop
            success = False
            text = ""
            
            for attempt in range(1, MAX_RETRIES + 1):
                success, text = ocr_image(driver, path, pg, attempt)
                
                if success:
                    # Save individual page file immediately
                    page_file = os.path.join(OUTPUT_DIR, f"page_{pg:03d}.txt")
                    with open(page_file, "w", encoding="utf-8") as f:
                        f.write(text)
                    
                    current_batch_pages.append((pg, text))
                    session_pages.append((pg, text))
                    completed.add(pg)
                    progress_data['completed'] = completed
                    progress_data['last_saved'] = pg
                    
                    print(f"  💾 Individual page saved: page_{pg:03d}.txt")
                    break
                
                if attempt < MAX_RETRIES:
                    retry_wait = 10
                    print(f"  ↩️ Retrying in {retry_wait}s...")
                    time.sleep(retry_wait)
            
            if not success:
                print(f"  🚨 Failed after {MAX_RETRIES} attempts")
                session_failed.append((pg, fname))
                failed.add(pg)
                progress_data['failed'] = failed
                shutil.copy(path, os.path.join(FAILED_DIR, fname))
                print(f"  📂 Moved to failed/{fname}")
            
            # Batch save every BATCH_SAVE pages
            if len(current_batch_pages) >= BATCH_SAVE:
                batch_count += 1
                progress_data['batch_count'] = batch_count
                save_batch_output(current_batch_pages, batch_count)
                current_batch_pages = []
                print(f"  📦 Batch checkpoint complete!")
            
            # Save progress after each page
            save_progress(progress_data)
            
            # Random delay between pages
            if idx < len(files):
                delay = random.randint(MIN_DELAY, MAX_DELAY)
                print(f"⏱️ Waiting {delay}s before next page...")
                time.sleep(delay)
        
    except KeyboardInterrupt:
        print("\n\n⚠️ Interrupted by user (Ctrl+C)")
        print("💾 Progress has been saved. Run again to resume.")
    except Exception as e:
        print(f"\n❌ Unexpected error: {e}")
        import traceback
        traceback.print_exc()
    finally:
        # Save any remaining pages in current batch
        if current_batch_pages:
            batch_count += 1
            progress_data['batch_count'] = batch_count
            save_batch_output(current_batch_pages, batch_count)
        
        # Final progress save
        save_progress(progress_data)
        
        print("\n🔄 Closing browser...")
        driver.quit()
    
    # ─── Write final combined output ──────────────────────────────
    print("\n" + "="*60)
    print("FINAL SUMMARY")
    print("="*60)
    
    if session_pages:
        # Write combined file for all completed pages
        all_completed_pages = []
        for pg in sorted(completed):
            page_file = os.path.join(OUTPUT_DIR, f"page_{pg:03d}.txt")
            if os.path.exists(page_file):
                with open(page_file, 'r', encoding='utf-8') as f:
                    all_completed_pages.append((pg, f.read()))
        
        if all_completed_pages:
            out_file = os.path.join(OUTPUT_DIR, "all_pages.txt")
            with open(out_file, "w", encoding="utf-8") as out:
                for pg, text in all_completed_pages:
                    out.write(f"{'='*60}\n")
                    out.write(f"Page {pg}\n")
                    out.write(f"{'='*60}\n")
                    out.write(f"{text}\n\n")
            
            print(f"📄 Combined output updated: {out_file}")
        
        print(f"✅ This session: {len(session_pages)} pages processed successfully")
        print(f"📁 Individual pages: {OUTPUT_DIR}/page_*.txt")
        print(f"📦 Batch files: {OUTPUT_DIR}/batch_*.txt ({batch_count} batches total)")
    
    if session_failed:
        print(f"\n❌ Failed this session ({len(session_failed)}):")
        for pg, fname in sorted(session_failed):
            print(f"   • Page {pg}: {fname}")
        print(f"\n💡 Failed images saved to: {FAILED_DIR}/")
        print(f"   You can try processing these manually at {BASE_URL}")
    
    total_completed = len(completed)
    total_failed = len(failed)
    print(f"\n📊 Overall progress: {total_completed} completed, {total_failed} failed, {len(all_files)} total")
    
    remaining = len(all_files) - total_completed - total_failed
    if remaining > 0:
        print(f"⏳ Still to process: {remaining} pages")
        print(f"💡 Run the script again to continue from page {progress_data['last_saved'] + 1}")
    
    # Calculate success rate
    if total_completed + total_failed > 0:
        success_rate = (total_completed / (total_completed + total_failed) * 100)
        print(f"📈 Overall success rate: {success_rate:.1f}%")
    
    print("="*60)

if __name__ == "__main__":
    main()