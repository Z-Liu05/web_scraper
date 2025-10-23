import requests
from bs4 import BeautifulSoup
import csv
import re
from urllib.parse import urljoin, urlparse
import time
import os

# Base configuration
BASE_URL = "https://web.archive.org/web/20250708180027/https://www.myfootdr.com.au/"
START_URL = "https://web.archive.org/web/20250708180027/https://www.myfootdr.com.au/our-clinics/"
OUTPUT_FILE = 'myfootdr_clinics.csv'

HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)',
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
    'Accept-Language': 'en-US,en;q=0.9',
}

def get_soup(url):
    """Fetch a URL and return a BeautifulSoup object."""
    try:
        response = requests.get(url, headers=HEADERS, timeout=25)
        response.raise_for_status()
        soup = BeautifulSoup(response.content, 'html.parser')
        if not soup.find('html'):
            print(f"Warning: Invalid HTML at {url}")
            return None
        return soup
    except requests.exceptions.Timeout:
        print(f"Timeout: {url}")
        return None
    except requests.exceptions.RequestException as e:
        print(f"Request error: {url} - {e}")
        return None
    except Exception as e:
        print(f"Error parsing {url}: {e}")
        return None


def find_relevant_links(soup, current_url):
    """Find links to other clinic or region pages."""
    links = set()
    archive_domain_base = "https://web.archive.org"
    parsed_base = urlparse(BASE_URL)
    path_parts = parsed_base.path.strip('/').split('/')
    archive_prefix = "/" + "/".join(path_parts[:2]) + "/" if len(path_parts) >= 2 and path_parts[0] == 'web' else "/"
    if not archive_prefix.endswith('/'):
        archive_prefix += '/'

    region_articles = soup.select('div.featured-posts article.hentry[data-href]')
    for article in region_articles:
        href = article.get('data-href')
        if href:
            parsed_href = urlparse(href)
            if parsed_href.scheme and parsed_href.netloc:
                full_url = href
            elif href.startswith('/'):
                full_url = f"{archive_domain_base}{archive_prefix}https://www.myfootdr.com.au{href}"
            else:
                full_url = urljoin(current_url, href)
            if '/our-clinics/' in full_url and '/web/' in full_url:
                links.add(full_url)

    clinic_links = soup.select('div.regional-clinics a.feature-button[href]')
    for link_tag in clinic_links:
        href = link_tag.get('href')
        if href:
            parsed_href = urlparse(href)
            if parsed_href.netloc == "web.archive.org":
                full_url = href
            elif href.startswith('/'):
                full_url = f"{archive_domain_base}{archive_prefix}https://www.myfootdr.com.au{href}"
            else:
                full_url = urljoin(current_url, href)
            if '/our-clinics/' in full_url and '/web/' in full_url:
                links.add(full_url)

    links.discard(current_url)
    return links


def scrape_clinic_page(clinic_soup, url):
    """Extract clinic data (name, address, email, phone, services)."""
    data = {'Name of Clinic': '', 'Address': '', 'Email': '', 'Phone': '', 'Services': ''}

    try:
        sidebar = clinic_soup.find('div', class_='clinic-sidebar')
        metabox = clinic_soup.find('div', class_='clinic-metabox')
        if not sidebar and not metabox:
            return None
        contact_container = sidebar if sidebar else metabox

        name_tag = clinic_soup.find('h1', class_='page-title')
        if name_tag:
            data['Name of Clinic'] = name_tag.get_text(strip=True)
        else:
            title_tag = clinic_soup.find('title')
            if title_tag:
                raw_title = title_tag.get_text(strip=True)
                name_parts = re.split(r'\s*–\s*|\s*\|\s*', raw_title)
                if name_parts and name_parts[0]:
                    data['Name of Clinic'] = name_parts[0].strip()

        address_div = contact_container.find('div', class_='address')
        if address_div:
            for span in address_div.find_all('span', class_=re.compile(r'^i-')):
                span.decompose()
            address_link = address_div.find('a')
            if address_link:
                data['Address'] = address_link.get_text(separator=' ', strip=True)
            else:
                data['Address'] = address_div.get_text(separator=' ', strip=True)
            data['Address'] = re.sub(r'\s+', ' ', data['Address']).strip()

        phone_link = contact_container.find('a', href=re.compile(r'^tel:'))
        if phone_link:
            data['Phone'] = re.sub(r'^Call\s*', '', phone_link.get_text(strip=True), flags=re.IGNORECASE)

        email_link = contact_container.find('a', href=re.compile(r'mailto:'))
        if email_link:
            href = email_link.get('href', '')
            parsed_href = urlparse(href)
            email_path = parsed_href.path if parsed_href.path else href
            data['Email'] = email_path.split('mailto:')[-1].strip()

        services = []
        services_divs = clinic_soup.find_all('div', class_='featured-posts basic-cards listlayout fade-on-widget')
        for sdiv in services_divs:
            for article in sdiv.find_all('article'):
                h3 = article.find('h3')
                if h3 and h3.get_text(strip=True):
                    services.append(h3.get_text(strip=True))
        if not services:
            meta_desc = clinic_soup.find('meta', attrs={'property': 'og:description'})
            if meta_desc and meta_desc.get('content'):
                desc_text = meta_desc.get('content').strip()
                data['Services'] = f"Summary: {desc_text[:200]}..."
            else:
                data['Services'] = 'Not listed'
        else:
            data['Services'] = ' | '.join(sorted(set(services)))

        if not data['Name of Clinic'] or (not data['Address'] and not data['Phone']):
            return None

        return data
    except Exception as e:
        print(f"Error parsing page {url}: {e}")
        import traceback
        traceback.print_exc()
        return None


def main():
    """Main scraper logic: crawl pages, extract data, and save results."""
    all_clinic_data = []
    pages_to_scrape = [START_URL]
    pages_visited = set()
    request_count = 0
    max_requests = 300

    print(f"Starting clinic scraper for: {START_URL}")
    print("-" * 30)

    while pages_to_scrape and request_count < max_requests:
        url = pages_to_scrape.pop(0)
        if url in pages_visited:
            continue
        pages_visited.add(url)
        request_count += 1

        print(f"Visiting ({len(pages_visited)}/{request_count}): {url}")
        soup = get_soup(url)
        if not soup:
            print("  -> Failed to fetch or parse, skipping.")
            time.sleep(1)
            continue

        clinic_data = scrape_clinic_page(soup, url)
        if clinic_data:
            clinic_data['URL'] = url
            all_clinic_data.append(clinic_data)
            print(f"  -> Found Clinic: {clinic_data.get('Name of Clinic', 'N/A')}")
        else:
            new_links = find_relevant_links(soup, url)
            if new_links:
                for link in new_links:
                    if link not in pages_visited and link not in pages_to_scrape:
                        pages_to_scrape.append(link)

        time.sleep(1.0 + (request_count % 5) * 0.1)

    if request_count >= max_requests:
        print(f"\nWarning: Reached request limit ({max_requests}).")

    print("-" * 30)
    print(f"Scraping complete. Visited {len(pages_visited)} pages.")

    if all_clinic_data:
        unique_clinics_dict = {}
        for clinic in all_clinic_data:
            name = clinic.get('Name of Clinic', '').strip()
            address = clinic.get('Address', '').strip()
            key = (name, address)
            if name and address and key not in unique_clinics_dict:
                unique_clinics_dict[key] = clinic
        unique_clinics = list(unique_clinics_dict.values())

        print(f"Saving {len(unique_clinics)} clinics to {OUTPUT_FILE}")
        fieldnames = ['Name of Clinic', 'Address', 'Email', 'Phone', 'Services', 'URL']

        try:
            with open(OUTPUT_FILE, 'w', newline='', encoding='utf-8') as f:
                writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction='ignore')
                writer.writeheader()
                writer.writerows(unique_clinics)
            print(f"Data saved to {OUTPUT_FILE}")
        except Exception as e:
            print(f"Error writing CSV: {e}")
    else:
        print("No clinic data found.")


if __name__ == "__main__":
    main()

#post-note: Due to how old some of the archived websites are it was not possible to access it.