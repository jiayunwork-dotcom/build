:hide-toc:

*****
build
*****

A simple, correct Python packaging :std:term:`build frontend <Build Frontend>`.

build manages ``pyproject.toml``-based builds, invoking
:std:term:`build-backend <Build Backend>` hooks as appropriate to build a
:std:term:`distribution package <Distribution Package>`.
It is a simple build tool and does not perform any dependency management.

.. sphinx_argparse_cli::
  :module: build.__main__
  :func: main_parser
  :prog: python -m build
  :title: python -m build
  :usage_width: 97

.. note::

   A ``pyproject-build`` CLI script is also available, so that tools such as pipx_
   can use it.

By default build will build the package in an isolated
environment, but this behavior can be disabled with ``--no-isolation``.

Checking against another Python
--------------------------------

When ``--no-isolation`` is in use, ``--python PATH`` runs the build backend
with a different Python interpreter and checks that the build dependencies are
installed in *that* interpreter rather than the one running build:

.. code-block:: console

   $ python -m build --no-isolation --python /path/to/venv/bin/python .

The target interpreter is only inspected, never modified, and does not need
pip, packaging or build installed. The static ``build-system.requires`` and
the requirements reported by the backend are both checked, together with the
transitive ``Requires-Dist`` of every installed package; environment markers
are evaluated against the target interpreter. If anything is missing the
dependency chain is printed and the build exits with status ``1`` before any
build hook runs. ``--python`` requires ``--no-isolation`` and cannot be
combined with ``--skip-dependency-check``.

The same is available through the API via
``ProjectBuilder(source_dir, python_executable=PATH).check_dependencies(...)``
and ``build.check_dependency(requirement, python_executable=PATH)``.

.. toctree::
   :hidden:

   mission
   differences

.. toctree::
   :caption: Usage
   :hidden:

   installation
   changelog
   api

.. toctree::
   :caption: Contributing
   :hidden:

   test_suite
   release

.. toctree::
   :caption: Project Links
   :hidden:

   Source Code <https://github.com/pypa/build/>
   Issue Tracker <https://github.com/pypa/build/issues>

.. _pipx: https://github.com/pipxproject/pipx
