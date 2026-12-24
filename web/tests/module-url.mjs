// Components compiled in memory have a data: URL. Resolve the real language
// modules so fixtures share the same reactive preference as the component.
export function moduleURL(source) {
  const code = source.replace(/from '(\.{1,2}\/)+(i18n|webLanguage)\.ts'/g,
    (_, _base, name) => "from '" + new URL('../src/' + name + '.ts', import.meta.url).href + "'")
  return 'data:text/javascript;base64,' + Buffer.from(code).toString('base64')
}
