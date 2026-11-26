# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this file,
# You can obtain one at http://mozilla.org/MPL/2.0/.
#
# Copyright (c) 2022-2024, Markus Leiter <leiter@p2l2.com> | www.p2l2.com

from __future__ import annotations
import sys
from pathlib import Path
import subprocess
from subprocess import call, STDOUT
import os
from os.path import dirname
import logging
from glob import glob
from typing import Optional, List
import toml

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from vunit import VUnit

logger = logging.getLogger('vunit_helpers')
logger.setLevel(logging.WARNING)


def enable_debug_logging():
    """
    Sets the logging level of the module internal logger to DEBUG.
    """
    logger.setLevel(logging.DEBUG)



def get_git_repo_root_path():
    """
    Returns the absolute path to the git repository root
    Returns None if the current directory is not within a git repository
    """
    if call(["git", "branch"], stderr=STDOUT, stdout=open(os.devnull, 'w')) != 0:
        return None
        logger.warning(f"This is not a git repository!")

    else:
        git_repo_dir = subprocess.Popen(
        ['git', 'rev-parse', '--show-toplevel'], stdout=subprocess.PIPE).communicate()[0].rstrip().decode("utf-8")
        logger.debug(f"git repo path: {str(git_repo_dir)}")
    return Path(git_repo_dir)


def generate_rust_hdl_toml(VU, output_file, file_root_path, third_party_libs=[]):
    """
    Generate the toml file required by rust_hdl (vhdl_ls).

    Call this function after all sources were added to VUnit.
    Precompiled libraries are cannot be handled by rust_hdl.
    Therefor, precompiled UVVM libraries won't be covered in the toml file.

    Args:
        VU: A VUnit object file.
        output_file: A string containing the path to the output file.
        file_root_path: root path for relative filenames. The path is used to convert them to absolute paths
    """

    # TODO: check if precompiled libraries were added

    libs = VU.get_libraries()
    vhdl_ls = {"libraries": {}}
    for lib in libs:
        files = []
        for file in lib.get_source_files(allow_empty=True):
            if os.path.isabs(file.name):
                files.append(str(file.name))
            else:
                files.append(str(os.path.normpath(Path(file_root_path) / file.name)))

        vhdl_ls["libraries"].update(
            {
                lib.name: {
                    "files": files,
                    "is_third_party": lib.name in third_party_libs
                }
            }
        )
    with open(output_file, "w") as f:
        toml.dump(vhdl_ls, f)
    logger.debug(f"rust_hdl configuration was written to {output_file}")


def add_uvvm_sources(VU, uvvm_path, libraries=None, adaptations=None):
    """
    UVVM https://github.com/UVVM/UVVM is a free and Open Source Methodology and Library which can be used in combination with VUnit.
    Use add_uvvm_sources to add the UVVM sources from a given path.
    Since UVVM is not included in VUnit, it must be cloned separately.

    Usage examples:
    uvvm_libs = vunit_helpers.add_uvvm_sources(VU, uvvm_path="../UVVM") # To add all UVVM libraries
    vunit_helpers.set_ghdl_flags_for_UVVM(VU, uvvm_libs)
    vunit_helpers.set_nvc_flags_for_UVVM(VU, uvvm_libs)

    To decrease the compile duration, you can specify the libraries needed for simulation.
    The following example would compile  uvvm_util, uvvm_vvc_framework and bitvis_vip_clock_generator only:
    vunit_helpers.add_uvvm_sources(VU, uvvm_path="../UVVM", libraries=['uvvm_util', 'uvvm_vvc_framework','bitvis_vip_clock_generator'])

    UVVM provides txt files with compile information. There is one txt file that lists all libraries of UVVM called component_list.txt.
    Then, there is one file per component that lists all files of the library in compile order. This file is called compile_order.txt.

    :param uvvm_path: absolute or relative path pointing to the UVVM source directory e.g. '../UVVM'
    :param libraries: List of UVVM libraries that are used. If libraries is None, all UVVM libraries are added to VUnit
    :param adaptations: Path to a custom adaptations_pkg.vhd. It replaces uvvm_util/src/adaptations_pkg.vhd,
                        so the file must declare 'package adaptations_pkg' (plus a package body, if it needs one).

    Returns:
        The added UVVM libraries
    """

    # validate the adaptations path before any other work is done
    if adaptations != None:
        adaptations = Path(adaptations).resolve()
        if not adaptations.is_file():
            raise ValueError(f"Found no file named '{adaptations!s}'. Probably, the adaptations path is incorrect (adaptations={adaptations}).")

    # load the list of available UVVM components
    component_list_file = Path(uvvm_path) / "script" / "component_list.txt"
    if not Path(component_list_file).exists():
        raise ValueError(f"Found no file named '{component_list_file!s}'. Probably, the UVVM path is incorrect (uvvm_path={uvvm_path}).")

    uvvm_components = []
    with open(component_list_file) as f:
        uvvm_components = [s.strip() for s in f.readlines()] # read all components from component_list.txt
        uvvm_components = [s for s in uvvm_components if (not s.startswith("#")) and s] # remove comments and empty lines

    if libraries != None:
        # check if all given libraries are available in UVVM
        if not all(libname in uvvm_components for libname in libraries):
            raise ValueError(f"some requested libraries are not available in UVVM. Requested: {libraries}, Available UVVM Components: {uvvm_components}")
        uvvm_components = libraries

    uvvm_libs = []

    # add source files of the components
    for component in uvvm_components:
        lib = VU.add_library(component)
        uvvm_libs.append(lib)

        script_dir = Path(uvvm_path) / component / "script"
        source_files = []
        with open(script_dir / "compile_order.txt") as f:
            source_files = [s.strip() for s in f.readlines()] # read all lines including comments
            source_files = [s for s in source_files if (not s.startswith("#")) and s] # remove comments and empty lines
            #add the full path to the list of source files
            source_files = [os.path.abspath(script_dir / Path(s)) for s in source_files]

        if adaptations != None:
            source_files = [str(adaptations) if Path(s).name == "adaptations_pkg.vhd" else s for s in source_files]

        # add the files
        lib.add_source_files(source_files)

    return uvvm_libs

def add_precompiled_uvvm_libraries(VU, used_libraries, UVVM_root_path):
    """
    Add the passed UVVM libraries to VUnit.

    To compile UVVM using modelsim, use the script compile_all.do located at UVVM/script
    To compile UVVM using ghdl, use the script located at GHDL/src/scripts/vendors/compile-uvvm.ps1.
    Do not forget to set the InstallationDirectory and the DestinationDirectory in config.ps1!

    Args:
        VU: A VUnit object file.
        used_libraries: A list of uvvm libraries. E.g. ['uvvm_util','uvvm_vvc_framework','bitvis_vip_scoreboard','bitvis_vip_clock_generator']
        UVVM_root_path: root path pointing to the UVVM directory. E.g. get_git_repo_root_path() / "verification" / "uvvm"
    """
    logger.debug(f"Active simulator={VU.get_simulator_name()}")

    if VU.get_simulator_name() == "modelsim":
        for libname in used_libraries:
            location = UVVM_root_path / libname / "sim" / libname
            VU.add_external_library(libname, location)
            logger.debug(f"adding library {libname} from {str(location)}")
    elif VU.get_simulator_name() == "ghdl":
        for libname in used_libraries:
            location = UVVM_root_path / libname / "v08"
            VU.add_external_library(libname, location)
            logger.debug(f"adding library {libname} from {str(location)}")
    else:
        logger.error(
            f"Adding precompiled UVVM libraries for simulator {VU.get_simulator_name()} is not supported. You can use add_uvvm_sources() instead")

def add_uvvm_vvc_sources(VU, uvvm_path, vvc_paths=[]):
    """
    For components that are not part of UVVM, but use the UVVM VVC framework, this function can be
    used to add external VVCs (created with the VVC template script) to VUnit.

    Structure of the VVC folder is as follows:
    [vvc_folder]
    |-- [script]
    |   |-- compile_order.txt
    |-- [src]
    |   |-- *.vhd

    Usage example:
    vunit_helpers.add_uvvm_vvc_sources(VU, uvvm_path="./UVVM", vvc_paths=["../src/vip_custom_vvc"])

    Args:
        VU: A VUnit object file.
        uvvm_path: absolute or relative path pointing to the UVVM source directory e.g. '../UVVM'
        vvc_paths: List of absolute or relative paths pointing to the VVC directories

    Returns:
        The added UVVM libraries
    """

    uvvm_libs = []

    for vvc_path in vvc_paths:
        script_dir = Path(vvc_path) / "script"
        compile_order_file = script_dir / "compile_order.txt"
        if not compile_order_file.exists():
            raise ValueError(f"Found no file named '{compile_order_file!s}'. Probably, the VVC path is incorrect (vvc_path={vvc_path}).")

        with open(compile_order_file) as f:
            lines = [s.strip() for s in f.readlines()] # read all lines including comments

        # the library is named in the header, e.g. '# library vip_library_name'
        try:
            library_name = next(s.split()[2] for s in lines if s.startswith("# library "))
        except Exception:
            raise ValueError(f"Found no library name in the header of '{compile_order_file!s}'.") from None

        source_files = []
        for source_file in [s for s in lines if (not s.startswith("#")) and s]: # skip comments and empty lines
            #add the full path to the list of source files
            file_path = Path(os.path.abspath(script_dir / Path(source_file)))
            if not file_path.exists():
                # the file is no part of the VVC but of an UVVM component. Such paths are relative to
                # the UVVM root, which is the parent directory of every VVC that is part of UVVM
                file_path = Path(os.path.abspath(Path(uvvm_path) / os.path.relpath(file_path, os.path.abspath(Path(vvc_path).parent))))
                if not file_path.exists():
                    raise ValueError(f"Found no file named '{file_path!s}' which is listed in '{compile_order_file!s}'.")
            source_files.append(str(file_path))

        # add the files
        lib = VU.add_library(library_name)
        lib.add_source_files(source_files)
        uvvm_libs.append(lib)
        logger.debug(f"added {len(source_files)} source files of the VVC {vvc_path!s} to the library {library_name}")

    return uvvm_libs

def set_ghdl_flags_for_UVVM(VU, uvvm_libraries = None):
    """
    Set all necessary flags to compile UVVM with GHDL

    Args:
        VU: A VUnit object file.
        uvvm_libraries: list of the uvvm libraries, such that the flags are scoped to the libraries

    """

    if uvvm_libraries is None:
        # Library and VUnit both have the same `add_compile_option` method and are
        # thus interchangeable for this usecase
        uvvm_libraries = [VU]

    for lib in uvvm_libraries:
        # Flags which can be scoped to libraries
        lib.add_compile_option("ghdl.a_flags", value=[
            "-Wno-hide",
            "-fexplicit",
            "-Wbinding",
            "-Wno-shared",
            "--ieee=synopsys",
            "--no-vital-checks",
            "--std=08",
            "-frelaxed",
            "-frelaxed-rules",
        ])

    # Options required for all libraries if UVVM is used
    VU.add_compile_option("ghdl.a_flags", value=["-frelaxed"])
    VU.set_sim_option("ghdl.elab_flags", ["-frelaxed"])

    logger.debug(f"GHDL flags for UVVM were set")

def set_nvc_flags_for_UVVM(VU, uvvm_libraries = None):
    if uvvm_libraries is None:
        # Library and VUnit both have the same `add_compile_option` method and are
        # thus interchangeable for this usecase
        uvvm_libraries = [VU]

    for lib in uvvm_libraries:
        lib.add_compile_option("nvc.a_flags", ["--relaxed"])


def set_ghdl_flags_for_vunit(VU):
    """
    Set compile options to compile vunit_lib without warnings when using GHDL

    Example:
        VU = VUnit.from_argv()
        VU.add_vhdl_builtins()
        VU.add_com()
        vunit_helpers.set_ghdl_flags_for_vunit(VU)
    """

    vunit_lib = VU.get_libraries("vunit_lib")
    if vunit_lib is None:
        logger.error(
            "'vunit_lib' not found. Make sure add_vhdl_builtins() and add_com() were already called"
        )
        return

    vunit_lib.set_compile_option("ghdl.a_flags", value=["-Wno-hide"])


def set_preferred_viewer(VU: VUnit, viewer: str | list[str]) -> str | None:
    """
    Specify the preffered viewer for GHDL and NVC, or a list in descending order of preference.

    This checks for the given viewer(s) and picks the first available one.

    returns:
        The selected viewer or None if none of the listed viewers was found
    """

    import shutil

    viewers = [viewer] if isinstance(viewer, str) else viewer

    for candidate in viewers:
        if shutil.which(candidate):
            VU.set_sim_option("nvc.viewer.gui", candidate)
            VU.set_sim_option("ghdl.viewer.gui", candidate)
            return candidate

    return None

def set_preferred_simulator(simulator: str | list[str]) -> str | None:
    """
    Specify the preferred simulators in descending order.
    If 'VUNIT_SIMULATOR' is already set, this will not override that choice.
    This must be called before adding any libraries to the VUnit project.
    Best before creating the VUnit object.

    Example:
        vunit_helpers.set_preferred_simulator("nvc")
        VU = VUnit.from_argv()

    returns:
        The selected simulator or None if none of the listed simulators was found
    """

    from os import environ
    if environ.get("VUNIT_SIMULATOR"):
        return

    import vunit
    available_simulators = vunit.ui.SIMULATOR_FACTORY._detect_available_simulators()
    simulator_names = [sim.name for sim in available_simulators]

    candidates = [simulator] if isinstance(simulator, str) else simulator

    for candidate in candidates:
        if candidate in simulator_names:
            environ["VUNIT_SIMULATOR"] = candidate
            return candidate

    return None

def add_surfer_persistance(
    VU: VUnit, fresh_state: bool = False, surfer_dir: str | Path = Path("surfer"),
):
    """
    Add persistent state for the surfer waveform viewer when using the NVC or GHDL simulators.
    On first run of a testbench or testcase a new state empty state is created.
    Use Ctrl+S or save_state in surfer, to save the new state after adding signals to the waveform.

    Example:
        cli = VUnitCLI()
        cli.parser.add_argument("--fresh-surfer", action="store_true")
        args = cli.parse_args()
        VU = VUnit.from_args(args)

        vunit_helpers.add_surfer_persistance(VU, fresh_state=args.fresh_surfer)

    Args:
        VU: A VUnit object
        fresh_state: Clears the stored state for all of the run test cases
        surfer_dir: The directory in which to store the surfer state.
                    This is automatically git ignored.
    """

     # make surfer not polute the vunit output log
    os.environ["RUST_LOG"] = "error"

    os.makedirs(surfer_dir, exist_ok=True)

    if isinstance(surfer_dir, str):
        surfer_dir = Path(surfer_dir)

    # Ignore surfer directory in git
    if not os.path.isfile(surfer_dir / ".gitignore"):
        with open(surfer_dir / ".gitignore", "w") as f:
            f.write("*\n")

    libs = VU.get_libraries()
    for lib in libs:
        for tb in lib.get_test_benches(allow_empty=True):
            tb_dir = surfer_dir / tb.name
            command_file = tb_dir / "tb.sucl"
            state_file = tb_dir / "tb.state"

            tb.set_sim_option("nvc.viewer_script.gui", str(command_file))
            tb.set_sim_option("ghdl.viewer_script.gui", str(command_file))

            os.makedirs(tb_dir, exist_ok=True)
            with open(command_file, "w") as f:
                if (not os.path.isfile(state_file)) or fresh_state:
                    f.write(f"save_state_as {state_file}\n")
                else:
                    f.write(f"load_state {state_file}")


class File_pattern:
    def __init__(self, pattern, when_simulator_is=None, when_simulator_is_not=None):
        self.pattern = str(pattern)

        if isinstance(when_simulator_is, str):
            self.include_simulators = [when_simulator_is]
        else:
            self.include_simulators = when_simulator_is

        if isinstance(when_simulator_is_not, str):
            self.exclude_simulators = [when_simulator_is_not]
        else:
            self.exclude_simulators = when_simulator_is_not


def advanced_add_source_files(VU, lib, include_patterns,
                              exclude_patterns=None,
                              preprocessors=None,
                              include_dirs=None,
                              defines=None,
                              allow_empty=False,
                              vhdl_standard: Optional[str] = None,
                              no_parse=False,
                              file_type=None,
                              ):
    """
    Advanced method to include files in VUnit. This functions allows to specify include and exclude patterns for specific simulators.
    The function evaluates all include patterns first and removes all excluded files afterwards.

    Args:
        VU: A VUnit object file.
        lib: the lib where the files will be added
        include_patterns: A list of File_patterns that shall be added to the lib
        exclude_patterns: A list of File_patterns that shall be excluded from the include_patterns
        All other Arguments are derived from VUnit.library.add_source_files() and directly passed through

    """

    include_files:List[str] = []
    for file_pattern in include_patterns:
        if ((file_pattern.include_simulators == None) or (VU.get_simulator_name() in file_pattern.include_simulators)) and ((file_pattern.exclude_simulators == None) or not (VU.get_simulator_name() in file_pattern.include_simulators)):
            files = glob(file_pattern.pattern, recursive=True)
            if not files:
                logger.warning(
                    f"Include file pattern {file_pattern.pattern} did not match any file!")
            else:
                include_files += files
        else:
            logger.debug(
                f"include pattern {file_pattern.pattern} was not processed due to the used simulator ({VU.get_simulator_name()})")

    exclude_files:List[str] = []
    if exclude_patterns is not None:
        for file_pattern in exclude_patterns:
            if ((file_pattern.include_simulators == None) or (VU.get_simulator_name() in file_pattern.include_simulators)) and ((file_pattern.exclude_simulators == None) or not (VU.get_simulator_name() in file_pattern.include_simulators)):
                files = glob(file_pattern.pattern, recursive=True)
                if not files:
                    logger.warning(
                        f"Exclude file pattern {file_pattern.pattern} did not match any file!")
                else:
                    exclude_files += files
            else:
                logger.debug(
                    f"exclude pattern {file_pattern.pattern} was not processed due to the used simulator ({VU.get_simulator_name()})")

    file_names = [x for x in include_files if x not in exclude_files]


    for incl in include_files:
        logger.debug(f"including {incl}")
    for excl in exclude_files:
        logger.debug(f"excluding {excl}")
    for remaining in file_names:
        logger.debug(f"remaining {remaining}")

    lib.add_source_files(file_names,
                         preprocessors=preprocessors,
                         include_dirs=include_dirs,
                         defines=defines,
                         allow_empty=allow_empty,
                         vhdl_standard=vhdl_standard,
                         no_parse=no_parse,
                         file_type=file_type)
