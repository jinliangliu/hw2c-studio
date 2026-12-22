/**
 * useFirmwareProject — unpack a generated hw2c project zip, parse/edit its
 * CMake build options, and repack it for export.
 *
 * Design boundary: this module only rewrites two known CMake files
 * (toolchain.cmake, CMakeLists.txt). Every rewrite is an idempotent, exact
 * pattern substitution; patterns that cannot be found are reported as
 * warnings instead of silently corrupting the file. All other project files
 * are preserved byte-for-byte.
 */
import JSZip from 'jszip'

export type Optimization = '-O0' | '-Og' | '-O1' | '-O2' | '-O3' | '-Os'
export type DebugInfo = '-g0' | '-g' | '-g3'

export interface BuildOptions {
    optimization: Optimization
    debugInfo: DebugInfo
    warnings: boolean
    floatPrintf: boolean
    lto: boolean
    gcSections: boolean
    definitions: string[]
    linkerScript: string
}

export interface ApplyResult {
    files: Map<string, string>
    changed: boolean
    warnings: string[]
}

const TOOLCHAIN = 'toolchain.cmake'
const CMAKELISTS = 'CMakeLists.txt'

/* ---- zip I/O ----------------------------------------------------------- */

/** Unpack a generated project zip into a path → text map (directories skipped). */
export async function unpackProject(blob: Blob): Promise<Map<string, string>> {
    const zip = await JSZip.loadAsync(blob)
    const files = new Map<string, string>()
    const entries = Object.values(zip.files).filter(f => !f.dir)
    await Promise.all(entries.map(async entry => {
        const text = await entry.async('string')
        files.set(entry.name, text)
    }))
    return files
}

/** Repack a path → text map into a downloadable zip. */
export async function packProject(files: Map<string, string>): Promise<Blob> {
    const zip = new JSZip()
    for (const [path, text] of files) {
        zip.file(path, text)
    }
    return zip.generateAsync({ type: 'blob', compression: 'DEFLATE', compressionOptions: { level: 6 } })
}

/* ---- option parsing ---------------------------------------------------- */

function find(text: string, re: RegExp): string | null {
    const m = re.exec(text)
    return m ? m[1] : null
}

/** Read current build options from the generated CMake files. */
export function parseBuildOptions(files: Map<string, string>): BuildOptions {
    const tc = files.get(TOOLCHAIN) ?? ''
    const cm = files.get(CMAKELISTS) ?? ''
    const flags = find(tc, /set\(CMAKE_C_FLAGS_INIT\s+"([^"]*)"\)/) ?? ''
    const linkFlags = find(tc, /set\(CMAKE_EXE_LINKER_FLAGS_INIT\s+"([^"]*)"\)/) ?? ''

    const optRaw = find(flags, /(-O[0gs123]+)/)
    const dbgMatch = /(^|\s)(-g[0-3]?)(?=\s|$)/.exec(flags)
    const dbgRaw = dbgMatch ? dbgMatch[2] : null

    const defBlock = find(cm, /add_compile_definitions\(([\s\S]*?)\)/) ?? ''
    const definitions = defBlock
        .split('\n')
        .map(line => line.trim())
        .filter(line => line.length > 0 && !line.startsWith('#'))
    const linkerScript = find(cm, /set\(LINKER_SCRIPT\s+"([^"]+)"\)/) ?? ''

    return {
        optimization: (optRaw as Optimization) ?? '-Og',
        debugInfo: (dbgRaw === '-g0' || dbgRaw === '-g' || dbgRaw === '-g3' ? dbgRaw : '-g3') as DebugInfo,
        warnings: flags.includes('-Wall'),
        floatPrintf: /set\(HW2C_FLOAT_PRINTF\s+ON\b/.test(tc),
        lto: flags.includes('-flto') || linkFlags.includes('-flto'),
        gcSections: flags.includes('-ffunction-sections'),
        definitions,
        linkerScript,
    }
}

/* ---- option application ------------------------------------------------ */

/** Add or remove a whitespace-delimited flag in a flag string, idempotently. */
function toggleFlag(flags: string, flag: string, on: boolean): string {
    const has = flags.split(/\s+/).includes(flag)
    if (on && !has) return (flags + ' ' + flag).trim()
    if (!on && has) return flags.split(/\s+/).filter(f => f !== flag).join(' ')
    return flags
}

/**
 * Apply build options to the generated CMake files. Returns a NEW file map;
 * the input map is never mutated. Unknown patterns are reported, not guessed.
 */
export function applyBuildOptions(files: Map<string, string>, options: BuildOptions): ApplyResult {
    const next = new Map(files)
    const warnings: string[] = []
    let tc = next.get(TOOLCHAIN) ?? ''
    let cm = next.get(CMAKELISTS) ?? ''

    // --- toolchain.cmake: CMAKE_C_FLAGS_INIT (affects ALL targets) --------
    const cFlagsMatch = /set\(CMAKE_C_FLAGS_INIT\s+"([^"]*)"\)/.exec(tc)
    if (cFlagsMatch) {
        let flags = cFlagsMatch[1]
        // optimization: replace an existing -O<level>, else insert after -std=c99
        if (/-O[0gs123]+/.test(flags)) {
            flags = flags.replace(/-O[0gs123]+/, options.optimization)
        } else {
            flags = flags.replace(/(-std=c99)/, `$1 ${options.optimization}`)
        }
        // debug info: replace an existing standalone -g/-gN, else append
        if (/(^|\s)-g[0-3]?(?=\s|$)/.test(flags)) {
            flags = flags.replace(/(^|\s)-g[0-3]?(?=\s|$)/, (_m, lead: string) => `${lead}${options.debugInfo}`)
        } else {
            flags = (flags + ' ' + options.debugInfo).trim()
        }
        flags = toggleFlag(flags, '-Wall', options.warnings)
        flags = toggleFlag(flags, '-Wextra', options.warnings)
        flags = toggleFlag(flags, '-Wno-unused-parameter', options.warnings)
        flags = toggleFlag(flags, '-flto', options.lto)
        if (options.gcSections) {
            flags = toggleFlag(flags, '-fdata-sections', true)
            flags = toggleFlag(flags, '-ffunction-sections', true)
        } else {
            flags = toggleFlag(flags, '-fdata-sections', false)
            flags = toggleFlag(flags, '-ffunction-sections', false)
        }
        tc = tc.replace(/set\(CMAKE_C_FLAGS_INIT\s+"[^"]*"\)/, `set(CMAKE_C_FLAGS_INIT "${flags}")`)
    } else {
        warnings.push('toolchain.cmake: CMAKE_C_FLAGS_INIT 未找到，优化/调试/警告选项未应用')
    }

    // --- toolchain.cmake: linker flags -----------------------------------
    const linkMatch = /set\(CMAKE_EXE_LINKER_FLAGS_INIT\s+"([^"]*)"\)/.exec(tc)
    if (linkMatch) {
        let linkFlags = linkMatch[1]
        linkFlags = toggleFlag(linkFlags, '-flto', options.lto)
        linkFlags = toggleFlag(linkFlags, '-Wl,--gc-sections', options.gcSections)
        tc = tc.replace(
            /set\(CMAKE_EXE_LINKER_FLAGS_INIT\s+"[^"]*"\)/,
            `set(CMAKE_EXE_LINKER_FLAGS_INIT "${linkFlags}")`,
        )
    } else {
        warnings.push('toolchain.cmake: CMAKE_EXE_LINKER_FLAGS_INIT 未找到，链接选项未应用')
    }

    // --- toolchain.cmake: float printf -----------------------------------
    if (/set\(HW2C_FLOAT_PRINTF\s+(ON|OFF)\b/.test(tc)) {
        tc = tc.replace(
            /set\(HW2C_FLOAT_PRINTF\s+(ON|OFF)\b/,
            `set(HW2C_FLOAT_PRINTF ${options.floatPrintf ? 'ON' : 'OFF'}`,
        )
    } else {
        warnings.push('toolchain.cmake: HW2C_FLOAT_PRINTF 开关未找到')
    }

    // --- CMakeLists.txt: hal target flags (avoid overriding global flags) -
    if (/target_compile_options\(hal PRIVATE[^)]*\)/.test(cm)) {
        cm = cm.replace(
            /target_compile_options\(hal PRIVATE[^)]*\)/,
            'target_compile_options(hal PRIVATE)',
        )
    } else {
        warnings.push('CMakeLists.txt: hal target_compile_options 未找到（全局选项仍生效）')
    }

    // --- CMakeLists.txt: compile definitions -----------------------------
    if (/add_compile_definitions\([\s\S]*?\)/.test(cm)) {
        const body = options.definitions.map(d => '    ' + d).join('\n')
        cm = cm.replace(/add_compile_definitions\([\s\S]*?\)/, `add_compile_definitions(\n${body}\n)`)
    } else {
        warnings.push('CMakeLists.txt: add_compile_definitions 未找到，宏定义未应用')
    }

    // --- CMakeLists.txt: linker script -----------------------------------
    if (options.linkerScript && /set\(LINKER_SCRIPT\s+"[^"]*"\)/.test(cm)) {
        cm = cm.replace(/set\(LINKER_SCRIPT\s+"[^"]*"\)/, `set(LINKER_SCRIPT "${options.linkerScript}")`)
    } else if (options.linkerScript) {
        warnings.push('CMakeLists.txt: LINKER_SCRIPT 未找到')
    }

    next.set(TOOLCHAIN, tc)
    next.set(CMAKELISTS, cm)

    const changed = tc !== (files.get(TOOLCHAIN) ?? '') || cm !== (files.get(CMAKELISTS) ?? '')
    return { files: next, changed, warnings }
}

/** Trigger a browser download for a Blob. */
export function downloadBlob(blob: Blob, filename: string): void {
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = filename
    document.body.appendChild(a)
    a.click()
    document.body.removeChild(a)
    URL.revokeObjectURL(url)
}
