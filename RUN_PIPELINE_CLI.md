# Run Pipeline CLI (Ngan Gon)

Tai lieu nay danh rieng cho viec chay pipeline bang CLI, de doc nhanh tren server.

## 1) Chuan bi moi truong

```bash
cd /duong-dan/toi/stagingdimfact
source .venv/bin/activate
```

## 2) Lenh co ban

```bash
# Chay full pipeline: staging -> dim -> fact
bash scripts/run_pipeline_cli.sh all

# Chay tung stage
bash scripts/run_pipeline_cli.sh staging
bash scripts/run_pipeline_cli.sh dim
bash scripts/run_pipeline_cli.sh fact
```

## 3) Cleanup bang staging sau khi chay all

```bash
# Cleanup sau full pipeline (mode all)
bash scripts/run_pipeline_cli.sh all --cleanup

# Dry run: chi in bang se xoa, khong xoa that
CLEANUP_DRY_RUN=1 bash scripts/run_pipeline_cli.sh all --cleanup

# Chi xoa bang co tien to stg_ (khong xoa toan bo schema staging)
CLEANUP_ONLY_STG_PREFIX=1 bash scripts/run_pipeline_cli.sh all --cleanup
```

Mac dinh:
- Khong truyen `--cleanup` thi khong xoa bang staging.
- Truyen `--cleanup` thi cleanup duoc goi sau khi mode `all` chay xong.

## 4) Bien moi truong hay dung

```bash
# Doi so luong thread dbt
DBT_THREADS=4 bash scripts/run_pipeline_cli.sh all

# Doi timeout moi stage (giay)
STAGE_TIMEOUT_SEC=3600 bash scripts/run_pipeline_cli.sh all

# Doi project dir / profiles dir neu can
PROJECT_DIR=/opt/stagingdimfact DBT_PROFILES_DIR=$HOME/.dbt \
bash scripts/run_pipeline_cli.sh all
```

## 5) Kiem tra nhanh

```bash
bash scripts/run_pipeline_cli.sh --help
```
