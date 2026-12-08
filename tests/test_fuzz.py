"""Short randomised stress run: crashes, network faults, Kraken errors, emergency stops and partial fills at random,
checking after every step that the owner's coins are never sold, sells never exceed what Tideline holds, no buy
overspends, every fill is counted once, and the books match Kraken at the end. TIDELINE_FUZZ=200 runs more seeds."""
import os, sys, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fuzz_safety


class RandomFaults(unittest.TestCase):
    def test_invariants_hold_under_random_faults(self):
        seeds = int(os.environ.get("TIDELINE_FUZZ", "12"))
        problems = {}
        for s in range(seeds):
            p = fuzz_safety.run(s, 40)
            if p:
                problems[s] = p[:3]
        self.assertEqual(problems, {})


if __name__ == "__main__":
    unittest.main()
