# SPDX-License-Identifier: Apache-2.0
"""Keep the bound native method only on a checked same-kind range miss."""

from hybrid import Hybrid


class Retain(Hybrid):
    """The direct builder and a single synchronous stream fix the binding context."""

    keep_binding = True
