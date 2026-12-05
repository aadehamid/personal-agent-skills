"""Recognize package versions and match selected candidate files to their pins."""

import os
import re


SEMVER = re.compile(r"^\d+\.\d+\.\d+$")
PRERELEASE = re.compile(r"^\d+\.\d+\.\d+-[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*$")


def package_version(version, candidate=False):
    return bool(SEMVER.fullmatch(version) or (candidate and PRERELEASE.fullmatch(version)))


def package_version_key(version):
    core, _, pre = version.partition("-")
    ids = tuple((0, int(part)) if part.isdigit() else (1, part) for part in pre.split(".")) if pre else ()
    return tuple(map(int, core.split("."))), not pre, ids


def check_candidate_inputs(releases, packages, data, shapes):
    """The candidate must project exactly its pinned data and include all of its package shapes."""
    folder = os.path.realpath(releases)
    data_paths = {os.path.realpath(path) for path in data}
    shape_paths = {os.path.realpath(path) for path in shapes}
    pinned_data = {os.path.join(folder, module, version, f"{module}.ttl") for module, version in packages.items()}
    pinned_shapes = {os.path.join(folder, module, version, "shapes.ttl") for module, version in packages.items()}
    fails = []
    if data_paths != pinned_data or len(data_paths) != len(data):
        fails.append(("inputs", "Inputs: candidate data must be exactly one file per package pin"))
    if not pinned_shapes <= shape_paths or len(shape_paths) != len(shapes):
        fails.append(("inputs", "Inputs: candidate shapes must include each pinned package's shapes once"))
    return fails
