"""
HSE UK Enforcement Notices Scraper 
=====================================================
Extrae avisos del registro público de la HSE
(Health and Safety Executive) del Reino Unido.

URL base: https://resources.hse.gov.uk/notices/
Licencia datos: Open Government Licence v3.0
Robots.txt (www.hse.gov.uk):
  - Rutas permitidas para scraping: /notices/ (no figura en ningún Disallow)
  - Única URL de notices en Disallow es una página concreta con PN=20 y SN vacío,
    que NO coincide con nuestra query (SN=F).
"""

import requests
from bs4 import BeautifulSoup
import pandas as pd
import time, random, logging, os, re
from datetime import datetime
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type
from fake_useragent import UserAgent
from tqdm import tqdm

# ─── CONFIGURACIÓN ────────────────────────────────────────────────────────────

BASE_URL   = "https://resources.hse.gov.uk/notices"
LIST_URL   = BASE_URL + "/notices/notice_list.asp?PN={page}&ST=N&rdoNType=&NT=&SN=F&EO=LIKE&SF=RN&SV=&SO=DNIS"
DETAIL_URL = BASE_URL + "/notices/notice_details.asp?SF=CN&SV={notice_id}"
BREACH_URL = BASE_URL + "/breach/breach_list.asp?ST=B&SN=F&EO=%3D&SF=NN&SV={notice_id}"

OUTPUT_DIR      = os.path.join(os.path.dirname(__file__), "..", "dataset")
OUTPUT_FILE     = os.path.join(OUTPUT_DIR, "hse_enforcement_notices.csv")
CHECKPOINT_FILE = os.path.join(OUTPUT_DIR, "checkpoint.txt")

MIN_DELAY  = 1.0
MAX_DELAY  = 3.0
MAX_RETRIES = 3

# ─── LOGGING ──────────────────────────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler(), logging.FileHandler("scraper.log", encoding="utf-8")],
)
logger = logging.getLogger(__name__)


# ─── SESIÓN HTTP ──────────────────────────────────────────────────────────────

def build_session() -> requests.Session:
    """Sesión con User-Agent rotativo y cabeceras de navegador real."""
    ua = UserAgent()
    session = requests.Session()
    session.headers.update({
        "User-Agent":      ua.random,
        "Accept":          "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-GB,en;q=0.9",
        "Accept-Encoding": "gzip, deflate, br",
        "Connection":      "keep-alive",
        "Referer":         "https://resources.hse.gov.uk/notices/default.asp",
    })
    logger.info(f"User-Agent: {session.headers['User-Agent']}")
    return session


# ─── FETCH CON REINTENTOS ─────────────────────────────────────────────────────

@retry(
    stop=stop_after_attempt(MAX_RETRIES),
    wait=wait_exponential(multiplier=2, min=4, max=15),
    retry=retry_if_exception_type((requests.ConnectionError, requests.Timeout)),
    reraise=True,
)
def fetch(session: requests.Session, url: str) -> BeautifulSoup:
    """Descarga con delay aleatorio (scraping responsable) + reintentos."""
    time.sleep(random.uniform(MIN_DELAY, MAX_DELAY))
    session.headers.update({"User-Agent": UserAgent().random})
    resp = session.get(url, timeout=15)
    resp.raise_for_status()
    return BeautifulSoup(resp.text, "lxml")


# ─── LISTADO ──────────────────────────────────────────────────────────────────

def get_total_pages(session: requests.Session) -> int:
    """Lee el número total de páginas del listado."""
    soup = fetch(session, LIST_URL.format(page=1))
    m = re.search(r"Page\s+\d+\s+of\s+(\d+)", soup.get_text())
    if m:
        total = int(m.group(1))
        logger.info(f"Total páginas: {total}")
        return total
    links = soup.find_all("a", href=re.compile(r"PN=\d+"))
    if links:
        return max(int(re.search(r"PN=(\d+)", a["href"]).group(1)) for a in links)
    raise RuntimeError("No se puede leer el total de páginas.")


def parse_notice_list(soup: BeautifulSoup) -> list[dict]:
    """Extrae los avisos de una página de listado."""
    rows = []
    table = soup.find("table")
    if not table:
        return rows
    for tr in table.find_all("tr")[1:]:
        cols = tr.find_all("td")
        if len(cols) < 6:
            continue
        link = cols[0].find("a")
        if not link:
            continue
        rows.append({
            "notice_id":       link.get_text(strip=True),
            "recipient_name":  cols[1].get_text(strip=True),
            "notice_type":     cols[2].get_text(strip=True),
            "issue_date":      cols[3].get_text(strip=True),
            "local_authority": cols[4].get_text(strip=True),
            "main_activity":   cols[5].get_text(strip=True),
        })
    return rows


# ─── DETALLE DEL AVISO ───────────────────────────────────────────────────

def _extract_description(raw: str, notice_id: str) -> str:
    """
    Formato A: "315660152 - texto\n\n315660243 - texto"
    Formato B: "Notice Serial Number: ... 315660152\ntexto\n..."
    Si no hay IDs en el texto devuelve el raw completo.

    Extrae solo el párrafo del notice_id actual cuando la celda
    description  agrupa varios avisos del mismo receptor.
    """
    clean = raw.replace("\r\n", "\n").strip()
    ids_found = re.findall(r'\b(3\d{8})\b', clean)

    # caso de descripción simple o ID no localizado
    if not ids_found or notice_id not in ids_found:
        return clean 

    # Formato A: split por inicio de un ID seguido de " - "
    parts = re.split(r'(?=\b3\d{8}\s*[-\u2013])', clean)
    for part in parts:
        if part.strip().startswith(notice_id):
            return re.sub(r'^3\d{8}\s*[-\u2013]\s*', '', part.strip()).strip()

    # Formato B: split por "Notice Serial Number" y buscar el ID
    parts_b = re.split(r'(?=Notice Serial Number)', clean, flags=re.I)
    for part in parts_b:
        if notice_id in part:
            return part.strip()

    return clean.replace('\r', ' ').replace('\n', ' ')


def parse_notice_detail(soup: BeautifulSoup, notice_id: str) -> dict:
    detail = {
        "notice_type_detail":  "",
        "description":         "",
        "compliance_date":     "",
        "revised_compliance":  "",
        "result":              "",
        "address":             "",
        "region":              "",
        "local_authority_det": "",
        "industry":            "",
        "main_activity_code":  "",
        "main_activity_desc":  "",
        "location_type":       "",
        "hse_group":           "",
        "hse_directorate":     "",
        "hse_division":        "",
        "recipient_id":        "",
    }

    # Extraer Recipient ID
    link = soup.find("a", href=re.compile(r"recipient_details\.asp"))
    if link:
        m = re.search(r"SV=(\d+)", link.get("href", ""))
        if m:
            detail["recipient_id"] = m.group(1)

    is_prohibition = False

    for table in soup.find_all("table"):
        for row in table.find_all("tr"):
            cells = row.find_all(["td", "th"])
            
            # Recorremos las celdas de 2 en 2 (índices 0, 2, 4...)
            # Esto maneja filas de 2 o 4 celdas sin problemas lógicos.
            for i in range(0, len(cells) - 1, 2):
                label = cells[i].get_text(strip=True).lower()
                
                # Usamos ", " como separador para que los <br> de la dirección se conviertan en comas y sea legible
                val = cells[i+1].get_text(separator=", ", strip=True)

                if "notice type" in label:
                    detail["notice_type_detail"] = val
                    is_prohibition = "prohibition" in val.lower()
                elif "description" in label:
                    detail["description"] = _extract_description(val, notice_id) 
                elif "compliance date" in label and "revised" not in label:
                    detail["compliance_date"] = val
                elif "revised compliance" in label:
                    detail["revised_compliance"] = val
                elif "result" in label:
                    detail["result"] = val
                elif "address" in label:
                    detail["address"] = val
                elif "region" in label:
                    detail["region"] = val
                elif "local authority" in label:
                    detail["local_authority_det"] = val
                elif "industry" in label:
                    detail["industry"] = val
                elif "main activity" in label:
                    parts = val.split(" - ", 1)
                    detail["main_activity_code"] = parts[0].strip()
                    if len(parts) > 1:
                        detail["main_activity_desc"] = parts[1].strip()
                elif "type of location" in label:
                    detail["location_type"] = val
                elif "hse group" in label:
                    detail["hse_group"] = val
                elif "hse directorate" in label:
                    detail["hse_directorate"] = val
                elif "hse division" in label:
                    detail["hse_division"] = val

            # Por si hay filas mal formateadas en el HTML antiguo del HSE las reformateamos
            if len(cells) > 0:
                row_text = row.get_text(separator="|", strip=True)
                if not detail["region"]:
                    m = re.search(r"Region\|([^\|]{3,60})", row_text, re.I)
                    if m and m.group(1).strip().lower() not in ("local authority", "hse group", ""):
                        detail["region"] = m.group(1).strip()
                if not detail["hse_division"]:
                    m = re.search(r"HSE Division\|([^\|]{3,60})", row_text, re.I)
                    if m:
                        detail["hse_division"] = m.group(1).strip()
                if not detail["hse_directorate"]:
                    m = re.search(r"HSE Directorate\|([^\|]{3,60})", row_text, re.I)
                    if m:
                        detail["hse_directorate"] = m.group(1).strip()

    # Ausencia de compliance en Prohibition Notices
    # Unicamente se especifica como NA
    if is_prohibition:
        if not detail["compliance_date"]:
            detail["compliance_date"] = "N/A (Prohibition Notice)"
        if not detail["result"]:
            detail["result"] = "N/A (Prohibition Notice)"

    return detail


# ─── INFRACCIONES ─────────────────────────────────────────────────────────────

def parse_breaches(soup: BeautifulSoup) -> tuple[int, str]:
    """
    Tabla real del HSE: Notice | Breach ID | Recipient's Name | Act or Regulation
    - cols[0]: enlace al notice (notice_details.asp) + notice_id
    - cols[1]: breach sequence number (001, 002...)
    - cols[2]: recipient name
    - cols[3]: act or regulation (legislación)
    No existe breach_details.asp — el ID que usamos es notice_id + breach_seq.
    """
    breaches_list = []

    table = soup.find("table")
    if not table:
        return 0, ""

    for tr in table.find_all("tr")[1:]:
        cols = tr.find_all("td")
        if len(cols) < 4:
            continue

        # cols[0] contiene el enlace al notice, extraemos el notice_id
        link = cols[0].find("a")
        notice_ref = ""
        if link:
            m = re.search(r"SV=(\d+)", link.get("href", ""))
            if m:
                notice_ref = m.group(1)

        # cols[1] es el número de secuencia de la infracción (001, 002...)
        breach_seq = cols[1].get_text(strip=True)

        # cols[3] es la legislación infringida
        leg = cols[3].get_text(strip=True).replace('\r', ' ').replace('\n', ' ')

        if leg:
            breaches_list.append(f"({notice_ref}-{breach_seq}, {leg})")

    count = len(breaches_list)
    breach_details_str = " | ".join(breaches_list)
    return count, breach_details_str


# ─── CHECKPOINT ───────────────────────────────────────────────────────────────

def load_checkpoint() -> int:
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    if os.path.exists(CHECKPOINT_FILE):
        with open(CHECKPOINT_FILE) as f:
            try:
                return int(f.read().strip())
            except ValueError:
                pass
    return 1


def save_checkpoint(page: int) -> None:
    with open(CHECKPOINT_FILE, "w") as f:
        f.write(str(page))


# ─── PIPELINE ─────────────────────────────────────────────────────────────────

def scrape(max_pages: int | None = None) -> None:
    """
    Pipeline completo. Navegación autónoma en 3 niveles:
      listado (paginado) → detalle del aviso → infracciones

    Args:
        max_pages: Limita páginas (None = dataset completo ~3058 pág).
    """
    session     = build_session()
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    total_pages = get_total_pages(session)
    if max_pages:
        total_pages = min(total_pages, max_pages)
        logger.info(f"Modo limitado: {total_pages} páginas.")

    start_page  = load_checkpoint()
    if start_page > 1:
        logger.info(f"Reanudando desde página {start_page}.")

    all_records: list[dict] = []
    if os.path.exists(OUTPUT_FILE) and start_page > 1:
        all_records = pd.read_csv(OUTPUT_FILE).to_dict("records")
        logger.info(f"{len(all_records)} registros previos cargados.")

    for page in tqdm(range(start_page, total_pages + 1), desc="Páginas", unit="pág"):
        logger.info(f"Página {page}/{total_pages}")
        try:
            list_soup = fetch(session, LIST_URL.format(page=page))
        except Exception as e:
            logger.error(f"Error página {page}: {e}. Saltando.")
            continue

        for summary in parse_notice_list(list_soup):
            nid = summary["notice_id"]
              

            try:
              det_soup = fetch(session, DETAIL_URL.format(notice_id=nid))
              detail   = parse_notice_detail(det_soup, nid)
            except Exception as e:
                logger.warning(f"Error detalle {nid}: {e}")
                detail = {}
    
            try:
                br_soup             = fetch(session, BREACH_URL.format(notice_id=nid))
                breach_count, breach_details   = parse_breaches(br_soup)
            except Exception as e:
                logger.warning(f"Error breaches {nid}: {e}")
                breach_count, breach_details   = 0, ""

            all_records.append({
                **summary, **detail,
                "breach_count":   breach_count,
                "breach_details": breach_details,
                "scraped_at":   datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
            })

        if page % 5 == 0:
            _save_csv(all_records)
            save_checkpoint(page + 1)
            logger.info(f"Checkpoint pág {page}. Total: {len(all_records)}")

    _save_csv(all_records)
    if os.path.exists(CHECKPOINT_FILE):
        os.remove(CHECKPOINT_FILE)
    logger.info(f"Completado. {len(all_records)} registros → {OUTPUT_FILE}")


def _save_csv(records: list[dict]) -> None:
    if not records:
        return
    df = pd.DataFrame(records)
    for col in df.select_dtypes(include=['object']):
        df[col] = df[col].astype(str).str.replace(r'[\r\n]+', ' ', regex=True)
    col_order = [
        "notice_id", "recipient_name", "recipient_id",
        "notice_type", "notice_type_detail",
        "issue_date", "compliance_date", "revised_compliance", "result",
        "address", "local_authority", "local_authority_det", "region",
        "industry", "main_activity", "main_activity_code", "main_activity_desc",
        "location_type", "hse_group", "hse_directorate", "hse_division",
        "breach_count", "breach_details", "description", "scraped_at",
    ]
    extra = [c for c in df.columns if c not in col_order]
    df = df[[c for c in col_order if c in df.columns] + extra]
    df.to_csv(OUTPUT_FILE, index=False, encoding="utf-8-sig")


# ─── MAIN ─────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser(description="HSE Enforcement Notices Scraper")
    p.add_argument("--max-pages", type=int, default=None,
                   help="Número máximo de páginas (omitir = todo el dataset).")
    args = p.parse_args()
    scrape(max_pages=args.max_pages)
