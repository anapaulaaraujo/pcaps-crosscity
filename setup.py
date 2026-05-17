"""Setup script for pcaps-crosscity."""

from setuptools import setup, find_packages
from pathlib import Path

readme = Path(__file__).parent / "README.md"
long_description = readme.read_text(encoding="utf-8") if readme.exists() else ""

setup(
    name="pcaps-crosscity",
    version="1.0.0",
    description="Cross-city replication module for the P-CAPS smart urban safety system.",
    long_description=long_description,
    long_description_content_type="text/markdown",
    author="Ana Paula de Barros Araujo, Ana Paula Cabral Seixas Costa",
    author_email="anapaula.araujo@ufpe.br",
    url="https://github.com/YOUR-USERNAME/pcaps-crosscity",
    license="MIT",
    packages=find_packages(exclude=["tests", "examples"]),
    python_requires=">=3.10",
    install_requires=[
        "numpy>=1.24",
        "pandas>=2.0",
        "scipy>=1.10",
        "scikit-learn>=1.3",
        "statsmodels>=0.14",
    ],
    extras_require={
        "examples": [
            "geopandas>=0.13",
            "matplotlib>=3.7",
            "folium>=0.14",
            "requests>=2.31",
            "python-dotenv>=1.0",
            "pyarrow>=12.0",
            "jupyter>=1.0",
        ],
        "dev": [
            "pytest>=7.4",
            "black>=23.0",
            "ruff>=0.1",
        ],
    },
    classifiers=[
        "Development Status :: 4 - Beta",
        "Intended Audience :: Science/Research",
        "License :: OSI Approved :: MIT License",
        "Operating System :: OS Independent",
        "Programming Language :: Python :: 3",
        "Programming Language :: Python :: 3.10",
        "Programming Language :: Python :: 3.11",
        "Programming Language :: Python :: 3.12",
        "Topic :: Scientific/Engineering",
        "Topic :: Scientific/Engineering :: GIS",
        "Topic :: Scientific/Engineering :: Information Analysis",
    ],
    keywords="crime prediction urban safety smart cities replication",
)
