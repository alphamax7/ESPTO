import urandom as secrets


def bit_length(n):
    if n == 0:
        return 0
    bits = 0
    while n >> bits:
        bits += 1
    return bits


def rand_below(n):
    if n <= 0:
        raise ValueError("n must be positive")
    bits = bit_length(n)
    chunks = (bits + 31) // 32
    while True:
        r = 0
        for _ in range(chunks):
            r = (r << 32) | secrets.getrandbits(32)
        r &= (1 << bits) - 1
        if r < n:
            return r


def is_prime(n, rounds=32):
    if n < 2:
        return False

    small_primes = (2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37)

    for p in small_primes:
        if n % p == 0:
            return n == p

    d = n - 1
    s = 0

    while d % 2 == 0:
        s += 1
        d //= 2

    for _ in range(rounds):
        a = rand_below(n - 3) + 2
        x = pow(a, d, n)

        if x == 1 or x == n - 1:
            continue

        for _ in range(s - 1):
            x = pow(x, 2, n)
            if x == n - 1:
                break
        else:
            return False

    return True


def random_prime(digits):
    if digits < 1:
        raise ValueError("Digits must be positive")

    if digits == 1:
        return secrets.choice([2, 3, 5, 7])

    lower = 10 ** (digits - 1)
    upper = 10 ** digits - 1

    while True:
        n = rand_below(upper - lower + 1) + lower
        n |= 1

        if n <= upper and is_prime(n):
            return n


def main():
    digits = int(input("Number of digits: "))
    count = int(input("How many primes: "))

    for i in range(count):
        print(random_prime(digits))


main()