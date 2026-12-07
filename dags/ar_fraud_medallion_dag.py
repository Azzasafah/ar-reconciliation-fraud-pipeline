from datetime import datetime, timedelta
from pathlib import Path

import pytest
from airflow import DAG
from airflow.operators.python import PythonOperator

from scripts.extract_bronze import extract_bronze
from scripts.load_gold import load_gold
from scripts.transform_silver import transform_silver
from scripts.validate_bronze import validate_bronze

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def run_dq_tests() -> None:
    test_file = PROJECT_ROOT / "tests" / "test_data_quality.py"
    exit_code = pytest.main(["-v", str(test_file)])
    if exit_code != 0:
        raise RuntimeError(f"Data quality test suite failed (pytest exit code {exit_code})")


default_args = {
    "owner": "finance-data-engineering",
    "depends_on_past": False,
    "email_on_failure": False,
    "email_on_retry": False,
    # Retry transient Postgres/network hiccups; all downstream tasks overwrite tables idempotently
    "retries": 2,
    "retry_delay": timedelta(minutes=2),
}

with DAG(
    dag_id="ar_fraud_medallion_pipeline",
    description="End-to-end AR reconciliation and fraud detection across Bronze, Silver, and Gold schemas",
    default_args=default_args,
    start_date=datetime(2026, 1, 1),
    schedule="@daily",
    catchup=False,
    max_active_runs=1,
    tags=["finance", "ar-reconciliation", "medallion", "fraud-audit"],
) as dag:
    t_extract_bronze = PythonOperator(
        task_id="extract_bronze",
        python_callable=extract_bronze,
    )

    t_validate_bronze = PythonOperator(
        task_id="validate_bronze",
        python_callable=validate_bronze,
    )

    t_transform_silver = PythonOperator(
        task_id="transform_silver",
        python_callable=transform_silver,
    )

    t_load_gold = PythonOperator(
        task_id="load_gold",
        python_callable=load_gold,
    )

    t_run_dq_tests = PythonOperator(
        task_id="run_dq_tests",
        python_callable=run_dq_tests,
    )

    # Validation gates Silver/Gold so malformed raw inputs fail fast before overwriting marts
    t_extract_bronze >> t_validate_bronze >> t_transform_silver >> t_load_gold >> t_run_dq_tests
