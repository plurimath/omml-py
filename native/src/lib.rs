//! The CPython extension: `_native` delegates to the engine's PyO3
//! transport, the way the omml gem's extension delegates to the magnus
//! tier. Round-trip semantics stay in the engine; this crate only names
//! the module the wheel imports.

use pyo3::prelude::*;

#[pymodule]
fn _native(module: &Bound<'_, PyModule>) -> PyResult<()> {
    omml::python::init(module)
}
