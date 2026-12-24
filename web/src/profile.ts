import { tr } from './i18n.ts'
import { Bird, BookOpen, Cat, Coffee, Flower2, Leaf, Moon, Mountain, Rabbit, Sparkles, Sun, UserRound } from '@lucide/vue'

export const avatarIcons = [
  { value: 'user', get label() { return tr('人物') }, icon: UserRound }, { value: 'cat', get label() { return tr('猫咪') }, icon: Cat },
  { value: 'bird', get label() { return tr('小鸟') }, icon: Bird }, { value: 'rabbit', get label() { return tr('兔子') }, icon: Rabbit },
  { value: 'leaf', get label() { return tr('绿叶') }, icon: Leaf }, { value: 'flower', get label() { return tr('花朵') }, icon: Flower2 },
  { value: 'sun', get label() { return tr('太阳') }, icon: Sun }, { value: 'moon', get label() { return tr('月亮') }, icon: Moon },
  { value: 'mountain', get label() { return tr('山峦') }, icon: Mountain }, { value: 'coffee', get label() { return tr('咖啡') }, icon: Coffee },
  { value: 'book', get label() { return tr('书本') }, icon: BookOpen }, { value: 'sparkles', get label() { return tr('星光') }, icon: Sparkles },
]
export const avatarColors = [
  { value: 'sage', get label() { return tr('松绿') } }, { value: 'blue', get label() { return tr('雾蓝') } }, { value: 'rose', get label() { return tr('烟粉') } },
  { value: 'amber', get label() { return tr('暖金') } }, { value: 'violet', get label() { return tr('暮紫') } }, { value: 'slate', get label() { return tr('岩灰') } },
]
export function profileDraft(user: any) {
  return { username: user.username, display_name: user.display_name || '', avatar_icon: user.avatar_icon || 'user', avatar_color: user.avatar_color || 'sage' }
}
export function profileName(user: any) { return user?.display_name || user?.username || tr('个人空间') }
