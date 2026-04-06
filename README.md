# HSE UK Enforcement Notices Scraper

## Integrantes del grupo

- Integrante 1: [Pablo Padmiño]
- Integrante 2: [Sergio Alcudia]

---

## Descripción

Este repositorio contiene el código de web scraping desarrollado para la **Práctica 1** de la asignatura *Tipología y Ciclo de Vida de los Datos* (M2.851, UOC).

El scraper extrae el **Registro Público de Avisos de Aplicación Coercitiva** de la HSE (Health and Safety Executive) del Reino Unido, disponible en:

> https://resources.hse.gov.uk/notices/

Los datos obtenidos incluyen todos los Improvement Notices y Prohibition Notices emitidos en los últimos 5 años por la HSE contra empresas e individuos que han incumplido la legislación de salud y seguridad laboral en el Reino Unido.

---

## Estructura del repositorio

```
├── README.md                   ← Este fichero
├── requirements.txt            ← Dependencias Python
├── source/
│   └── scraper.py              ← Script principal de scraping
└── dataset/
    └── hse_enforcement_notices.csv   ← Dataset resultante (CSV)
```

---

## Instalación

Se recomienda usar un entorno virtual:

```bash
# Crear entorno virtual
python -m venv venv

# Activar (Linux/macOS)
source venv/bin/activate

# Activar (Windows)
venv\Scripts\activate

# Instalar dependencias
pip install -r requirements.txt
```

---

## Uso

### Ejecución completa (~30 573 avisos, ~3 058 páginas)

```bash
python source/scraper.py
```

El proceso puede tardar varias horas dado el delay responsable entre peticiones (1–3 s). El script guarda un checkpoint cada 5 páginas, por lo que se puede interrumpir y reanudar sin perder progreso.

### Ejecución de prueba (primeras N páginas)

```bash
# Procesar solo las primeras 10 páginas (~100 avisos)
python source/scraper.py --max-pages 10

# Procesar solo las primeras 50 páginas (~500 avisos)
python source/scraper.py --max-pages 50
```

### Parámetros disponibles

| Parámetro | Tipo | Descripción | Por defecto |
|---|---|---|---|
| `--max-pages` | int | Limita el número de páginas procesadas | `None` (todas) |

---

## Campos del dataset

| Campo | Tipo | Descripción |
|---|---|---|
| `notice_id` | String | Identificador único del aviso |
| `recipient_name` | String | Nombre empresa o individuo sancionado |
| `recipient_id` | Integer | ID interno HSE del receptor |
| `notice_type` | Categórico | Improvement Notice / Prohibition Notice |
| `issue_date` | Fecha (DD/MM/YYYY) | Fecha de emisión del aviso |
| `compliance_date` | Fecha | Fecha límite para cumplir |
| `revised_compliance` | Fecha | Fecha de cumplimiento revisada (si aplica) |
| `result` | Categórico | Ongoing / Complied / Withdrawn |
| `address` | String | Dirección del lugar de la infracción |
| `local_authority` | String | Autoridad local |
| `region` | String | Región de Gran Bretaña |
| `industry` | String | Sector industrial |
| `main_activity_code` | String | Código SIC de actividad |
| `location_type` | Categórico | Fixed / Mobile |
| `hse_division` | String | División HSE responsable |
| `breach_count` | Integer | Número de infracciones del aviso |
| `breach_details` | String | Legislación infringida (separada por \|) |
| `description` | Texto | Descripción textual del aviso |
| `scraped_at` | Timestamp ISO 8601 | Momento de extracción |

---

## Consideraciones éticas y legales

- Los datos son de **acceso público** y están publicados por la HSE bajo **Open Government Licence v3.0**.
- El `robots.txt` de `www.hse.gov.uk` **no prohíbe** el scraping de la sección `/notices/` con los parámetros utilizados.
- El script implementa delays aleatorios (1–3 s) entre peticiones para no saturar el servidor.
- Se usa rotación de User-Agent para identificarse como cliente legítimo.
- No se recolectan datos personales más allá de los ya publicados en el registro oficial.

---

## DOI del dataset en Zenodo

> https://doi.org/10.5281/zenodo.XXXXXXX 

---

## Licencia del código

MIT License — ver fichero LICENSE.

## Licencia del dataset

Open Government Licence v3.0 / CC BY 4.0 — con atribución a la Health and Safety Executive (HSE), Reino Unido.
