"""Build the optional GM8 byte-transform accelerator: python setup.py build_ext --inplace."""
from setuptools import Extension, find_packages, setup

setup(name="iwanna-toolkit", version="1.0.1", packages=find_packages(),
      package_data={"iwtoolkit.gm8": ["runner/gm8emulator.exe", "runner/LICENCE.md"]},
      ext_modules=[Extension("iwtoolkit.gm8._crypto", ["iwtoolkit/gm8/_crypto.c"], optional=True)])
