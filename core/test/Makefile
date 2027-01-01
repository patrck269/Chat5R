CC ?= gcc
CFLAGS ?= -std=c99 -O2 -Wall -Wextra -Werror -g -DC5R_FAST -DC5R_LR
CORE = ../c5r_golay.c ../c5r_frame.c ../c5r_huff.c ../c5r_link.c ../c5r_line.c ../c5r_lr.c ../c5r_strd.c

all: test_vectors test_vectors_combine test_vectors_strd test_vectors_nohuff test_xtal test_data

vectors.h: gen_vectors.py ../../spec/vectors.json ../../spec/vectors-longrange.json ../../spec/vectors-strd.json
	python3 gen_vectors.py vectors.h

test_vectors: test_vectors.c $(CORE) ../c5r.h ../c5r_lr.h ../c5r_strd.h ../c5r_port.h vectors.h
	$(CC) $(CFLAGS) -o $@ test_vectors.c $(CORE) -lm

test_vectors_combine: test_vectors.c $(CORE) ../c5r.h ../c5r_lr.h ../c5r_strd.h ../c5r_port.h vectors.h
	$(CC) $(CFLAGS) -DC5R_COMBINE -o $@ test_vectors.c $(CORE) -lm

test_vectors_strd: test_vectors.c $(CORE) ../c5r.h ../c5r_lr.h ../c5r_strd.h ../c5r_port.h vectors.h
	$(CC) $(CFLAGS) -DC5R_COMBINE -DC5R_STRD -DC5R_XTAL -o $@ test_vectors.c $(CORE) -lm

# decoder-only Huffman build (K5 flash fallback): must still compile and decode
test_vectors_nohuff: test_vectors.c $(CORE) ../c5r.h ../c5r_lr.h ../c5r_strd.h ../c5r_port.h vectors.h
	$(CC) $(CFLAGS) -DC5R_NO_HUFF_ENC -c -o /dev/null ../c5r_huff.c
	touch $@

test_xtal: test_xtal.c ../c5r_xtal.c ../c5r_xtal.h ../c5r_strd.h $(CORE)
	$(CC) $(CFLAGS) -DC5R_STRD -o $@ test_xtal.c ../c5r_xtal.c ../c5r_strd.c ../c5r_lr.c ../c5r_golay.c ../c5r_frame.c -lm

test_data: test_data.c $(CORE) ../c5r.h ../c5r_lr.h ../c5r_strd.h ../c5r_port.h
	$(CC) $(CFLAGS) -DC5R_STRD -DC5R_DATA -o $@ test_data.c $(CORE) -lm

# clocks of several stations, a few seconds for some days of simulated time
time_sim: time_sim.c time_station.c $(CORE) ../c5r.h ../c5r_lr.h ../c5r_strd.h ../c5r_port.h
	$(CC) $(CFLAGS) -DC5R_STRD -DC5R_XTAL -DC5R_TEST_BUILD $(TIME_SIM) -fPIC -shared -o time_station.so time_station.c $(CORE)
	$(CC) -O2 -Wall -Wextra -Werror -o $@ time_sim.c -ldl -lm

clean:
	rm -f time_sim time_station.so test_vectors test_vectors_combine test_vectors_strd test_vectors_nohuff test_xtal test_data vectors.h

.PHONY: all clean
