# 🛒 Grocery Price Tracker (Sổ Giá Của Mẹ)

A lightweight, mobile-first web application built to track daily household grocery prices and visualize spending trends — engineered with automated **Ansible** deployments, **systemd** service management, nightly **SQLite** backups, and **Prometheus/Grafana** observability on an **Azure Ubuntu VM**.

🔗 **Live Demo:** [https://bidendev.duckdns.org](https://bidendev.duckdns.org) *(open access, no login required)*

---

## ✨ Key Features

- **Mobile-First UI (Tailwind CSS):** Clean, fast interface optimized for quick price logging and lookup on mobile devices.
- **Quick Search & Barcode Scanning:** Instantly search items or scan barcodes to log and compare prices.
- **Top 10 Frequently Purchased Items:** Automatically aggregates purchase frequency directly from SQLite.
- **Interactive Price Trend Charts (Chart.js):** Visualizes item price fluctuations and recording history over time.
- **Production-Ready Operations:** Automated health checks (`/health`), SSL termination, nightly online DB backups, and private metrics monitoring.

---

## 🏗️ System Architecture

```mermaid
flowchart LR
    User["📱 User Browser"] -->|HTTPS / Let's Encrypt| DNS["DuckDNS<br/>bidendev.duckdns.org"]
    DNS --> Nginx["Nginx Reverse Proxy<br/>(Azure Ubuntu VM)"]
    Nginx -->|HTTP :8000| App["FastAPI + Uvicorn<br/>(systemd: price-app)"]
    App --> DB[("SQLite<br/>/opt/price-app/data/prices.db")]
    Cron["Cron Job<br/>19:00 UTC daily"] -->|sqlite3 .backup<br/>14-day retention| Backups[("Backups<br/>/data/backups/")]

    WSL["💻 Control Node (WSL)<br/>Ansible + scripts/deploy.sh"] -->|SSH Deploy| App
    Mon["📊 Local Docker (WSL)<br/>Prometheus + Grafana"] <-->|Persistent SSH Tunnel<br/>:18000 -> :8000| App
```

---

## 🛠️ Tech Stack

| Layer | Technology |
| :--- | :--- |
| **Backend** | Python 3.10+, FastAPI, Uvicorn, SQLite |
| **Frontend** | HTML5, Vanilla JS, Tailwind CSS, Chart.js |
| **Infrastructure** | Microsoft Azure VM (Ubuntu), Nginx, Certbot (Let's Encrypt), DuckDNS, `systemd` |
| **Automation (IaC)** | Ansible (`ansible/deploy.yml`, `ansible/nginx.yml`), Bash (`scripts/deploy.sh`) |
| **Monitoring** | Prometheus, Grafana, Docker Compose (over SSH tunnel) |
| **Testing** | Pytest (`tests/test_api.py`) |

---

## ⚙️ DevOps & Operational Highlights

- **Zero-Data-Loss Deployments:** `ansible/deploy.yml` syncs only application code (`main.py`, `requirements.txt`, `static/`) to `/opt/price-app/` and never touches the production `data/` directory.
- **Post-Deploy Health Verification:** Every Ansible run flushes service restart handlers and verifies `http://127.0.0.1:8000/health` returns `200 OK` before completing.
- **Automated Nightly Backups:** A cron job executes an online SQLite `.backup` daily at `19:00 UTC` (`02:00 ICT`) into `/opt/price-app/data/backups/` and automatically prunes backups older than 14 days.
- **Private Observability:** Metrics endpoints are never exposed to the public internet; Prometheus on the local Docker host scrapes the Azure VM strictly through an encrypted SSH tunnel.

---

## 📁 Project Structure

```text
.
├── ansible/
│   ├── deploy.yml             # App deployment, venv, systemd, backup cron & health check
│   ├── nginx.yml              # Nginx reverse proxy & SSL setup
│   └── inventory.example.ini  # Inventory template (no credentials committed)
├── monitoring/
│   ├── docker-compose.yml     # Local Prometheus & Grafana stack
│   └── prometheus.yml         # Scrape configuration via SSH tunnel
├── scripts/
│   └── deploy.sh              # One-command Ansible deployment wrapper
├── static/
│   └── index.html             # Frontend UI (Tailwind CSS + Chart.js)
├── tests/
│   └── test_api.py            # Automated API tests
├── ansible.cfg                # Default Ansible configuration
├── main.py                    # FastAPI application & SQLite logic
├── requirements.txt           # Production dependencies
└── requirements-dev.txt       # Development & testing dependencies
```

---

## 🚀 Getting Started (Local Development)

```bash
# 1. Clone the repository
git clone [https://github.com/](https://github.com/)Biden/Web-of-mom.git
cd Web-of-mom

# 2. Create and activate a virtual environment
python3 -m venv .venv
source .venv/bin/activate

# 3. Install dependencies
pip install -r requirements.txt -r requirements-dev.txt

# 4. Run the development server
uvicorn main:app --reload

# 5. Run automated tests
pytest
```

Open `http://127.0.0.1:8000` in your browser.

---

## 📦 Deployment & Monitoring

### Deploy to Azure VM with Ansible
1. Copy the inventory template and configure your target host:
   ```bash
   cp ansible/inventory.example.ini ansible/inventory.ini
   ```
2. Run the deployment script (add `-k -K` if using SSH/sudo passwords):
   ```bash
   ./scripts/deploy.sh
   ```

### Start Local Monitoring Stack
1. Open an SSH tunnel forwarding the remote FastAPI port to local port `18000`:
   ```bash
   ssh -N -L 18000:127.0.0.1:8000 <user>@bidendev.duckdns.org
   ```
2. Launch Prometheus & Grafana:
   ```bash
   cd monitoring && docker compose up -d
   ```

---

## 📸 Screenshots

### Main Dashboard & Price Trend Chart
![Main Dashboard & Price Trend Chart](docs/ui-preview.png)

### Grafana Monitoring Dashboard
![Grafana Monitoring Dashboard](docs/grafana-dashboard.png)