#!/usr/bin/env python3
"""Run the projection with the maintained local store recipes."""

from contextlib import contextmanager
import os
from pathlib import Path
import sys
import urllib.parse

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
from run_projection import Driver, Failed, main, q, error_line  # noqa: E402

DEFAULTS = {"neo4j": {"compose_project": "lpg-local", "bolt_port": 17711},
            "jena": {"compose_project": "lpg-jena", "port": 13031},
            "explore_fuseki": {"compose_project": "lpg-explore", "port": 13032},
            "triplestore_fuseki": {"compose_project": "lpg-triplestore", "port": 13030}}


class ManagedDriver(Driver):
    """Use local stores with an explicit lifecycle owned by this run."""

    managed_defaults = DEFAULTS
    source_option = "--source"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.compose = str(Path(__file__).with_name("compose.yaml"))
        self.fusekis = []

    # the local Neo4j
    def run_dir(self):
        return self.out_file("neo4j-run")

    def neo4j_env(self, password="unused"):
        return {**os.environ, "LPG_RUN": self.run_dir(), "NEO4J_PASSWORD": password,
                "LPG_BOLT_PORT": str(self.cfg["neo4j"]["bolt_port"])}

    def neo4j_compose(self):
        return ["docker", "compose", "-f", self.compose, "-p", self.cfg["neo4j"]["compose_project"]]

    def neo4j_down(self):
        code, _ = self.run(self.neo4j_compose() + ["--profile", "neo4j", "--profile", "fuseki", "down", "-v"],
                           env=self.neo4j_env(), capture=True)
        if code != 0:
            raise Failed(f"docker compose down (Neo4j) exited {code}")
        self.local_up = False

    def password(self):
        values = {}
        with open(os.path.join(self.run_dir(), "run.env"), encoding="utf-8") as f:
            for line in f:
                key, _, value = line.strip().partition("=")
                values[key] = value
        return values["PASSWORD"]

    def local(self):
        if not self.local_up:
            raise Failed("the local Neo4j is not up: run the load step in this run")
        return ["--uri", f"bolt://127.0.0.1:{self.cfg['neo4j']['bolt_port']}"], {**os.environ, "NEO4J_PASSWORD": self.password()}

    # Fuseki
    def fuseki_up(self, compose, project, port, port_var, profile=None):
        env = {**os.environ, port_var: str(port)}
        base = ["docker", "compose", "-f", compose, "-p", project] + (["--profile", profile] if profile else [])
        self.run(base + ["down", "-v"], env=env, capture=True)
        self.fusekis.append((base, env))
        self.call("docker compose up (Fuseki)", base + ["up", "-d", "--build"], env=env)
        ask = f"http://127.0.0.1:{port}/ds/query?" + urllib.parse.urlencode({"query": "ASK {}"})
        for _ in range(60):
            if self.ready(ask):
                return f"http://127.0.0.1:{port}/ds"
            self.sleep(2)
        raise Failed("Fuseki did not start")

    def fuseki_down(self, base_env):
        base, env = base_env
        code, _ = self.run(base + ["down", "-v"], env=env, capture=True)
        if code != 0:
            raise Failed(f"docker compose down (Fuseki) exited {code}")
        if base_env in self.fusekis:   # tracked until removed, so finish() retries a failed removal
            self.fusekis.remove(base_env)

    def rdf_store_fuseki(self, key):
        c = self.cfg[key]
        return self.fuseki_up(os.path.join(self.cfg["rdf_store"], "docker", "compose.yaml"), c["compose_project"],
                              c["port"], "RDF_FUSEKI_PORT")

    @contextmanager
    def temporary_dataset(self, key):
        if key == "triplestore_fuseki":
            config = self.cfg[key]
            dataset = self.fuseki_up(self.compose, config["compose_project"], config["port"], "LPG_FUSEKI_PORT",
                                     profile="fuseki")
        else:
            dataset = self.rdf_store_fuseki(key)
        handle = self.fusekis[-1]
        try:
            yield dataset
        finally:
            self.remove(lambda: self.fuseki_down(handle))

    def verify_projection(self):
        run = self.run_dir()
        self.neo4j_down()
        if os.path.isdir(run):
            import shutil
            shutil.rmtree(run)
        os.makedirs(run)
        os.chmod(run, 0o711)
        for sub in ("plugins", "import"):
            os.makedirs(os.path.join(run, sub))
            os.chmod(os.path.join(run, sub), 0o755)
        password = os.urandom(12).hex()
        fd = os.open(os.path.join(run, "run.env"), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(f"PROJECT={self.cfg['neo4j']['compose_project']}\nPORT={self.cfg['neo4j']['bolt_port']}\n"
                    f"PASSWORD={password}\n")
        env = self.neo4j_env(password)
        self.local_up = True   # from here on, the end of the run removes it
        self.call("docker compose up (Neo4j)", self.neo4j_compose() + ["--profile", "neo4j", "up", "-d"], env=env)
        for _ in range(100):
            _, logs = self.run(self.neo4j_compose() + ["logs", "neo4j"], env=env, capture=True)
            if "Started." in (logs or ""):
                break
            self.sleep(3)
        else:
            raise Failed("Neo4j did not start")
        self.sleep(5)
        o = self.out_file
        manual = ["--manual-cases", self.cfg["manual_cases"]] if "manual_cases" in self.cfg else []
        manual += self.sep_args()
        self.py("load_verify.py", "load_verify.py", "--config", self.cfg["projection_config"], *self.shape_args(),
                "--bolt", f"bolt://127.0.0.1:{self.cfg['neo4j']['bolt_port']}", "--import-dir", os.path.join(run, "import"),
                "--plugins-dir", os.path.join(run, "plugins"),
                "--merged", o("merged.ttl"), "--loadable", o("loadable.nt"), "--inferred", o("inferred.nt"),
                "--report", o("projection-report.json"), *manual, *self.data, env={**os.environ, "NEO4J_PASSWORD": password})
        self.py("build.py check-report", "build.py", "check-report", "--manifest", o("projection-manifest.json"),
                "--report", o("projection-report.json"))

    def start_jena(self):
        self.jena = self.rdf_store_fuseki("jena")

    def finish_jena(self):
        if self.cfg.get("keep_jena"):
            self.fusekis.pop()
            self.log(f"Jena left standing, loaded, on port {q(self.cfg['jena']['port'])}: its dataset is in memory, so a restart empties it")

    def prepare_rebuild(self):
        if self.local_up:
            self.neo4j_down()

    def adopt_child_cleanup(self, child):
        self.fusekis += child.fusekis
        self.local_up = self.local_up or child.local_up

    def finish(self):
        """Removes every container this run started, each attempt independent of the others, so one
        failed removal leaves no other running; a failure is said and does not hide the step's own."""
        teardowns = [lambda b=base_env: self.fuseki_down(b) for base_env in list(self.fusekis)]
        if self.local_up and not self.cfg.get("keep_neo4j"):
            teardowns.append(self.neo4j_down)
        for teardown in teardowns:
            self.remove(teardown)

    def remove(self, teardown):
        """Runs one container removal; a failure is said, never raised, so it cannot hide a step's own."""
        try:
            teardown()
        except Failed as exc:
            self.not_removed += 1
            self.log(f"WARNING {q(str(exc))}")
        except Exception as exc:  # noqa: BLE001 (any failure; the next removal still runs)
            self.not_removed += 1
            self.log(f"WARNING {q(error_line('a container could not be removed', exc))}")


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):   # the same bytes on every host
        stream.reconfigure(encoding="utf-8", errors=stream.errors)
    sys.stdout.reconfigure(line_buffering=True)
    sys.exit(main(sys.argv[1:], managed_driver=ManagedDriver))
