// Собрать пакеты Python в один архив и скомпилировать их тем же интерпретатором, который запустится в браузере.
// Запуск: node pack.mjs папка-pyodide архив-на-выходе колесо…
import fs from 'node:fs'
import path from 'node:path'
import { pathToFileURL } from 'node:url'

const [pyodide, target, ...wheels] = process.argv.slice(2)
const { loadPyodide } = await import(pathToFileURL(path.join(pyodide, 'pyodide.mjs')).href)
const python = await loadPyodide({ indexURL: pyodide + path.sep })
for (const wheel of wheels) python.unpackArchive(new Uint8Array(fs.readFileSync(wheel)), 'zip', { extractDir: '/pack' })
python.runPython(`
import compileall, os, shutil, zipfile
from pathlib import Path
from py_compile import PycInvalidationMode
root = Path('/pack')
for extra in ('objectmap/studio', 'objectmap/web', 'numpy/_core/tests', 'numpy/f2py', 'numpy/distutils', 'cv2/data', 'sqlalchemy/testing', 'alembic/templates'):
    shutil.rmtree(root / extra, True)
for tests in [p for p in root.rglob('tests') if p.is_dir()]:
    shutil.rmtree(tests, True)
# Alembic ищет миграции по расширению .py, AnyIO и OpenCV читают собственные файлы .py. Остальному исходники в браузере не нужны.
kept = [root / 'objectmap/migrations', root / 'anyio', root / 'cv2']
compileall.compile_dir(root, quiet=1, legacy=True, invalidation_mode=PycInvalidationMode.UNCHECKED_HASH)
for source in root.rglob('*.py'):
    if any(k in source.parents for k in kept):
        source.with_suffix('.pyc').unlink()
    else:
        source.unlink()
for junk in [*root.rglob('*.pyi'), *root.rglob('*.pxd'), *root.rglob('*.h')]:
    junk.unlink()
with zipfile.ZipFile('/pack.zip', 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
    for file in sorted(p for p in root.rglob('*') if p.is_file()):
        info = zipfile.ZipInfo(file.relative_to(root).as_posix(), (2026, 1, 1, 0, 0, 0))
        info.compress_type = zipfile.ZIP_DEFLATED
        archive.writestr(info, file.read_bytes())
`)
fs.writeFileSync(target, python.FS.readFile('/pack.zip'))
console.log(path.basename(target), fs.statSync(target).size)
