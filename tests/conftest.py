"""Isolate all tests before any backend import, independent of collection order."""
import os,tempfile
os.environ['AICUT_DATA_DIR']=tempfile.mkdtemp(prefix='yingxu_test_')
