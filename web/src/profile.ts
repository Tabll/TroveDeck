import { Bird, BookOpen, Cat, Coffee, Flower2, Leaf, Moon, Mountain, Rabbit, Sparkles, Sun, UserRound } from '@lucide/vue'

export const avatarIcons = [
  { value: 'user', label: '人物', icon: UserRound }, { value: 'cat', label: '猫咪', icon: Cat },
  { value: 'bird', label: '小鸟', icon: Bird }, { value: 'rabbit', label: '兔子', icon: Rabbit },
  { value: 'leaf', label: '绿叶', icon: Leaf }, { value: 'flower', label: '花朵', icon: Flower2 },
  { value: 'sun', label: '太阳', icon: Sun }, { value: 'moon', label: '月亮', icon: Moon },
  { value: 'mountain', label: '山峦', icon: Mountain }, { value: 'coffee', label: '咖啡', icon: Coffee },
  { value: 'book', label: '书本', icon: BookOpen }, { value: 'sparkles', label: '星光', icon: Sparkles },
]
export const avatarColors = [
  { value: 'sage', label: '松绿' }, { value: 'blue', label: '雾蓝' }, { value: 'rose', label: '烟粉' },
  { value: 'amber', label: '暖金' }, { value: 'violet', label: '暮紫' }, { value: 'slate', label: '岩灰' },
]
export function profileDraft(user: any) {
  return { username: user.username, display_name: user.display_name || '', avatar_icon: user.avatar_icon || 'user', avatar_color: user.avatar_color || 'sage' }
}
export function profileName(user: any) { return user?.display_name || user?.username || '个人空间' }
