"""PyFlumeNG setuptools configuration."""

from runpy import run_path

import setuptools

with open("README.md", "r", encoding="utf-8") as fh:
    long_description = fh.read()

setuptools.setup(
    name="PyFlumeNG",
    version=run_path("pyflumeng/_version.py")["__version__"],
    author="ChrisMandich",
    author_email="Chris@Mandich.net",
    description="Complete Flume API client with Personal API and portal capabilities",
    long_description_content_type="text/markdown",
    long_description=long_description,
    url="https://github.com/BookCatKid/PyFlumeNG",
    packages=setuptools.find_packages(exclude=["tests", "tests.*"]),
    package_data={"pyflumeng": ["py.typed"]},
    include_package_data=True,
    python_requires=">=3.11",
    classifiers=[
        "Programming Language :: Python :: 3",
        "Programming Language :: Python :: 3.11",
        "Programming Language :: Python :: 3.12",
        "Programming Language :: Python :: 3.13",
        "Programming Language :: Python :: 3.14",
        "Programming Language :: Python :: 3.15",
        "Operating System :: OS Independent",
    ],
    license="MIT",
    install_requires=[
        "aiohttp>=3.10",
        "pyjwt",
        "requests",
        "tzdata",
    ],
)
