.PHONY: help check rig test clean

help:
	@echo "make check   the promise, no cluster needed (7 tests, about 4 seconds)"
	@echo "make rig     the harness testing itself (9 checks, about 3 minutes)"
	@echo "make test    the guarantees on a live cluster (22 checks, about 10 minutes)"
	@echo "make clean   remove points, machines and disks left on the cluster"

check:
	python3 -m unittest discover -s tests/local -v

rig:
	python3 selftest.py

test:
	python3 test_all.py

clean:
	python3 -c 'import harness; harness.Rig().clean()'
