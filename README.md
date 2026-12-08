# ⚡ DocFlow — Serverless Document & Image Processing Pipeline

![AWS](https://img.shields.io/badge/AWS-Lambda%20%7C%20S3%20%7C%20DynamoDB%20%7C%20API%20GW-FF9900?style=flat-square&logo=amazonaws&logoColor=white)
![Terraform](https://img.shields.io/badge/IaC-Terraform%20%3E%3D1.5-7B42BC?style=flat-square&logo=terraform&logoColor=white)
![Python](https://img.shields.io/badge/Backend-Python%203.12-3776AB?style=flat-square&logo=python&logoColor=white)
![React](https://img.shields.io/badge/Frontend-React%2018%20%2B%20Vite-61DAFB?style=flat-square&logo=react&logoColor=black)
![GitHub Actions](https://img.shields.io/badge/CI%2FCD-GitHub%20Actions%20(OIDC)-2088FF?style=flat-square&logo=githubactions&logoColor=white)

An event-driven serverless pipeline for automated image thumbnailing and document text extraction. Upload an image, PDF, or text file from the React UI → it uploads directly to **Amazon S3** via a presigned URL → S3 triggers an **AWS Lambda** processor → thumbnails are stored in S3 and extracted metadata/text is saved to **Amazon DynamoDB** → the UI polls and displays the processed results.

All cloud infrastructure is provisioned with **Terraform** and deployed automatically via **GitHub Actions (OIDC)**. Includes a **zero-AWS local mock server** so you can run and test the entire workflow locally.

---

## Architecture

```text
 ┌──────────┐  1. POST /upload-url    ┌─────────────┐   ┌────────────┐
 │  React   │ ──────────────────────► │ API Gateway │──►│ API Lambda │
 │   UI     │ ◄───── presigned URL ───│  (HTTP API) │   └────────────┘
 └────┬─────┘                         └─────────────┘
      │ 2. PUT file directly to S3
      ▼
 ┌───────────────┐  3. ObjectCreated  ┌──────────────────┐
 │ S3: uploads   │ ─────────────────► │ Processor Lambda │
 └───────────────┘                    └───┬──────────┬───┘
                                          │          │
                          image thumbnail ▼          ▼ metadata + extracted text
                               ┌────────────────┐  ┌──────────────┐
                               │ S3: processed  │  │  DynamoDB    │
                               └────────────────┘  └──────┬───────┘
                                                          │ 4. GET /files
                                              React UI ◄──┘
```

### How It Works
1. **Request Upload URL** — The React UI calls `POST /upload-url` with filename, MIME type, and file size. The API Lambda validates the file type (with extension fallback for `.md` / `.csv`) and 10 MB size limit, then returns a 5-minute presigned S3 `PUT` URL.
2. **Direct-to-S3 Upload** — The browser uploads the file directly to the `uploads` S3 bucket without passing binary payloads through API Gateway or Lambda.
3. **Event-Driven Processing** — `s3:ObjectCreated:*` triggers the Processor Lambda:
   - **Images** → generates a `256×256` JPEG thumbnail (via Pillow) in the `processed` bucket.
   - **PDFs** → extracts up to 5,000 characters of text (via `pypdf`).
   - **Text files** → stores a UTF-8 preview (up to 5,000 characters).
4. **Live Results** — Metadata and previews are written to DynamoDB, and the React UI polls `GET /files` (returning presigned `GET` URLs for thumbnails) until processing completes.

---

## Supported Files & Limits

| Category | Extensions | MIME Types | Processing Output |
|---|---|---|---|
| **Images** | `.jpg`, `.jpeg`, `.png`, `.gif`, `.webp` | `image/*` | `256×256` JPEG thumbnail in S3 |
| **Documents** | `.pdf` | `application/pdf` | Extracted text preview (max 5,000 chars) |
| **Text / Data** | `.txt`, `.md`, `.csv` | `text/plain`, `text/markdown`, `text/csv` | UTF-8 text preview (max 5,000 chars) |

- **Max Upload Size:** `10 MB` (validated in UI, API Lambda, and Processor Lambda)
- **Presigned URL TTL:** `300 seconds` (5 minutes)

---

## Tech Stack

| Layer | Technology |
|---|---|
| **Frontend** | React 18, Vite 5 (drag-and-drop upload, live status polling) |
| **API** | Amazon API Gateway (HTTP API v2) + AWS Lambda (Python 3.12) |
| **Processing** | AWS Lambda (Python 3.12, Pillow 10.4, pypdf 4.3) |
| **Storage** | Amazon S3 (`uploads` + `processed` buckets) |
| **Database** | Amazon DynamoDB (`PAY_PER_REQUEST` on-demand billing) |
| **IaC** | Terraform (`>= 1.5`, AWS provider `~> 5.0`) |
| **CI/CD** | GitHub Actions with OIDC federation (no long-lived AWS keys) |

---

## Security Highlights

- **Direct Presigned Uploads:** Files go straight from browser to S3 using short-lived URLs (5 min); payloads never pass through API Lambda.
- **Least-Privilege IAM:** Each Lambda role is scoped strictly to the exact S3 bucket actions and DynamoDB operations it needs (`PutItem` vs. `Scan`).
- **Locked-Down Buckets:** Both `uploads` and `processed` S3 buckets block all public access and enforce SSE-S3 (`AES256`) encryption.
- **Cost & Retention Guardrails:** Raw uploads automatically expire after **30 days** via S3 lifecycle rules, and API Gateway enforces route throttling (`10 req/s`, burst `20`).
- **Input Validation:** Filenames are sanitized, MIME types are validated (with extension fallback), and upload sizes are capped at 10 MB.

---

## Project Structure

```text
serverless-doc-pipeline/
├── backend/
│   ├── api/
│   │   └── handler.py            # HTTP API Lambda (POST /upload-url, GET /files)
│   ├── processor/
│   │   ├── handler.py            # S3-triggered Lambda (thumbnails & text extraction)
│   │   └── requirements.txt      # Lambda runtime deps (Pillow, pypdf)
│   ├── tests/
│   │   ├── conftest.py
│   │   └── test_handlers.py      # Pytest unit test suite
│   ├── build.sh                  # Build Linux x86_64 Lambda zips (macOS/Linux/Git Bash)
│   ├── build.ps1                 # Windows PowerShell wrapper for build.py
│   ├── build.py                  # Cross-platform Lambda zip builder (Python)
│   ├── local_server.py           # Local mock server (no AWS account required)
│   └── requirements-dev.txt      # Local test dependencies (boto3, pytest)
├── frontend/
│   ├── src/
│   │   ├── App.jsx               # Drag-and-drop UI + polling + results list
│   │   ├── api.js                # API client for /upload-url and /files
│   │   ├── main.jsx
│   │   └── styles.css
│   ├── .env.example              # Environment template (VITE_API_URL)
│   ├── index.html
│   ├── package.json
│   └── vite.config.js
├── terraform/
│   ├── main.tf                   # S3, DynamoDB, IAM, Lambdas, API Gateway
│   ├── variables.tf              # Region, project name, CORS allowed origins
│   ├── outputs.tf                # api_url, bucket names, DynamoDB table
│   └── versions.tf               # Terraform & AWS provider constraints
└── .github/
    └── workflows/
        └── deploy.yml            # CI test + OIDC Terraform deploy on push to main
```

---

## Quick Start

### 1. Run Backend Unit Tests
```bash
pip install -r backend/requirements-dev.txt
pytest backend/tests -v
```

### 2. Run Locally (Without an AWS Account)
Test the entire upload → process → preview pipeline on your machine using filesystem storage:

```bash
# Terminal 1: Start the local mock API + S3 + Processor server (http://127.0.0.1:8000)
python backend/local_server.py
```

```bash
# Terminal 2: Configure frontend/.env and start the Vite dev server
cd frontend
cp .env.example .env      # defaults to VITE_API_URL=http://localhost:8000
npm install
npm run dev
```

Open **http://localhost:5173** and drag-and-drop a file to watch it process locally.

---

### 3. Deploy to AWS

#### Prerequisites
- AWS account & configured AWS CLI (`aws configure`)
- Terraform `>= 1.5`
- Python `3.12` + `pip` (`zip` required for `build.sh`; `build.ps1` uses Python's built-in `zipfile`)
- Node.js `20+`

#### Build & Provision Infrastructure
```bash
# Linux / macOS / Git Bash:
./backend/build.sh

# Windows (or cross-platform):
python backend/build.py
```

```bash
cd terraform
terraform init
terraform apply
```

Copy the `api_url` value printed by Terraform outputs.

#### Connect & Run the Frontend
```bash
cd frontend
cp .env.example .env      # set VITE_API_URL=<your Terraform api_url>
npm install
npm run dev
```

Open **http://localhost:5173**, upload a file, and inspect Lambda logs in **CloudWatch** (`/aws/lambda/doc-pipeline-processor`).

---

### 4. CI/CD (GitHub Actions)
1. Create an IAM Role in AWS trusting GitHub's OIDC provider for your repository with permissions to manage S3, DynamoDB, IAM, Lambda, and API Gateway.
2. Add the role ARN as a GitHub repository secret named `AWS_ROLE_ARN`.
3. Create an S3 bucket for Terraform remote state and uncomment the `backend "s3"` block in `terraform/versions.tf`.
4. Push to `main` → backend tests & frontend build run → Lambda zips are built and deployed via Terraform.

---

### Tear Down (Avoid AWS Costs)
```bash
cd terraform
terraform destroy
```

---

## API Reference

| Method & Path | Description | Request / Query | Response |
|---|---|---|---|
| `POST /upload-url` | Request a presigned S3 `PUT` URL | `{ "filename": "pic.png", "contentType": "image/png", "fileSize": 1024 }` | `{ "uploadUrl": "...", "key": "...", "contentType": "image/png" }` |
| `GET /files` | List processed files (newest first) | `?limit=50` (optional, `1–200`) | `{ "files": [ ... ] }` |

---

## Cost & Ideas to Extend

Everything deployed uses serverless pay-per-use pricing and fits comfortably within the AWS Free Tier for demo traffic.

- Add **Amazon Cognito** authentication on API Gateway so users only see their own files.
- Host the static React build on **S3 + CloudFront** and restrict `allowed_origins` in `terraform/variables.tf`.
- Integrate **Amazon Textract / Rekognition** for OCR on scanned images and automatic image tagging.
- Attach an **Amazon SQS Dead-Letter Queue (DLQ)** and CloudWatch Alarms for failed Lambda invocations.
- Add a `DELETE /files/{id}` endpoint to remove both DynamoDB records and S3 objects.
