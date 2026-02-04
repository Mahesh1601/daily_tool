from setuptools import setup, find_packages

setup(
    name="orchestrator",
    version="1.0.0",
    description="Airflow-like workflow orchestrator with TestNG, Linux, and Python support",
    author="Your Name",
    packages=find_packages(),
    install_requires=[
        "fastapi>=0.109.0",
        "uvicorn[standard]>=0.27.0",
        "sqlalchemy>=2.0.25",
        "apscheduler>=3.10.4",
        "pyyaml>=6.0.1",
        "python-multipart>=0.0.6",
        "alembic>=1.13.1",
        "python-dotenv>=1.0.0",
        "requests>=2.31.0",
        "jinja2>=3.1.3",
        "aiosmtplib>=3.0.1",
        "slack-sdk>=3.26.2",
        "click>=8.1.7",
        "rich>=13.7.0",
        "tabulate>=0.9.0",
    ],
    extras_require={
        "dev": [
            "pytest>=7.4.4",
            "pytest-asyncio>=0.23.3",
            "pytest-cov>=4.1.0",
            "httpx>=0.26.0",
        ]
    },
    entry_points={
        "console_scripts": [
            "orchestrator=orchestrator.cli.cli:cli",
        ],
    },
    python_requires=">=3.8",
)
