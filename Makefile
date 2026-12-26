.PHONY: help test rig clean

help:
	@echo "make rig     the harness testing itself (9 checks, about 3 minutes)"
	@echo "make test    the guarantees (20 checks, about 8 minutes)"
	@echo "make clean   remove points, machines and disks left on the cluster"

rig:
	python3 selftest.py

test:
	python3 test_all.py

clean:
	python3 -c 'import harness; harness.Rig().clean()'
