/** 示例项目模板：新用户「从模板创建」时预填剧本（含中英双语，格式与 AI 剧本一致，可直接生成分镜）。
内容为新原创短剧本，版权归属平台，用户可复制修改。 */

const T = {
  urban: {
    genre: { zh: "都市逆袭", en: "Urban comeback" },
    style: { zh: "快节奏、强钩子", en: "Fast-paced, hook-heavy" },
    idea: {
      zh: "便利店店员被豪门找到，竟是失踪多年的继承人",
      en: "A convenience-store clerk is tracked down by a wealthy family — she is the long-lost heir",
    },
    script: {
      zh: `【第一场】日·内·便利店
（午后，林小雨在收银台理货。门铃响，西装男人顾承泽进店。）
林小雨：欢迎光临，需要点什么？
顾承泽：一瓶水。（打量她）你是林小雨？
林小雨：我们……认识吗？
顾承泽：（递上名片）顾氏集团，顾承泽。三年前雨夜救过我爷爷的人，是你。

【第二场】夜·内·出租屋
（林小雨捏着名片发呆，室友凑过来。）
室友：顾氏集团？那可是千亿豪门！
林小雨：（苦笑）豪门找上门，未必是好事。

【第三场】日·外·顾氏集团大门
（林小雨被保安拦下，顾承泽亲自迎出，众人侧目。）
顾承泽：从现在起，她的话，就是我的意思。
林小雨：（低声）你们顾家的水，比我想的深。

【第四场】夜·内·顾宅书房
（顾老爷子推来一份文件。）
顾老爷子：签了它，顾氏三成股份是你的。但有人，不想让你活着离开这座城市。
林小雨：（攥紧文件）那就让他们来试试。`,
      en: `[Scene 1] Day · Int · Convenience store
(Afternoon. Lin Xiaoyu stocks the counter. The door chimes; Gu Chengze, in a suit, walks in.)
Lin Xiaoyu: Welcome. What can I get you?
Gu Chengze: A bottle of water. (studying her) You are Lin Xiaoyu?
Lin Xiaoyu: Do we... know each other?
Gu Chengze: (handing a card) Gu Group. Three years ago, in the rain, you saved my grandfather.

[Scene 2] Night · Int · Rental room
(Lin Xiaoyu stares at the card; her roommate leans in.)
Roommate: Gu Group? That's a hundred-billion-dollar family!
Lin Xiaoyu: (wry smile) When a family like that finds you, it is never good news.

[Scene 3] Day · Ext · Gu Group HQ gate
(Guards stop Lin; Gu Chengze comes out himself; everyone stares.)
Gu Chengze: From now on, her words are my words.
Lin Xiaoyu: (quietly) Your family's water runs deeper than I thought.

[Scene 4] Night · Int · Gu study
(Old Master Gu slides over a document.)
Master Gu: Sign it, and thirty percent of Gu Group is yours. But someone in this city wants you gone.
Lin Xiaoyu: (gripping the file) Let them try.`,
    },
  },
  suspense: {
    genre: { zh: "悬疑反转", en: "Mystery & twists" },
    style: { zh: "冷峻、氛围感", en: "Cold, atmospheric" },
    idea: {
      zh: "夜班店员发现每天凌晨 2:22 都有一名不存在的顾客进店",
      en: "A night-shift clerk notices a customer who never existed enters at 2:22 AM, every night",
    },
    script: {
      zh: `【第一场】夜·内·便利店
（凌晨两点二十分，陈默独自守店，盯着监控。秒针跳过 2:22，一个白衣女人无声进门。）
陈默：（压低声音）她又来了……每晚都是这一分钟。
女人：（背对镜头）照旧。

【第二场】夜·内·便利店收银台
（女人放下一张旧报纸，日期是三年前。）
陈默：这报纸……三年前的今天？
女人：（终于回头，脸色苍白）三年前的今天，这家店发生火灾。你，是唯一没逃出来的人。
陈默：（僵住）不可能，我明明还活着……

【第三场】夜·内·便利店仓库
（陈默翻出旧报纸堆，头版：店员陈某遇难，年仅二十四。照片正是自己。）
陈默：（颤抖）如果我已经死了……那现在站在这里的，是什么？

【第四场】凌晨·内·便利店
（灯光骤灭。女人在黑暗中轻声说。）
女人：2:22 是你最后的记忆。跟我走，或者——再做一夜"活着的人"。
陈默：（望向门外渐亮的天）再给我一夜。这次，我要查出那场火是谁放的。`,
      en: `[Scene 1] Night · Int · Convenience store
(2:20 AM. Chen Mo minds the store alone, eyes on the monitor. The hand passes 2:22; a woman in white enters soundlessly.)
Chen Mo: (under his breath) She's here again... same minute, every night.
Woman: (facing away) The usual.

[Scene 2] Night · Int · Checkout counter
(She lays down an old newspaper, dated three years ago.)
Chen Mo: This paper... from this day, three years back?
Woman: (turning, pale) On this day three years ago, this store burned down. You were the only one who never made it out.
Chen Mo: (frozen) Impossible. I'm standing right here...

[Scene 3] Night · Int · Store room
(Chen digs out old papers. Front page: "Clerk Chen, 24, dies in fire." The photo is him.)
Chen Mo: (trembling) If I died... then what is standing here tonight?

[Scene 4] Dawn · Int · Convenience store
(The lights die. In the dark, the woman speaks softly.)
Woman: 2:22 is your last memory. Come with me — or stay one more night as a "living man".
Chen Mo: (watching the sky brighten outside) One more night. This time, I find out who lit that fire.`,
    },
  },
};

/** 模板选择器数据（新建项目弹窗用） */
export function templateList(lang) {
  const l = lang === "en" ? "en" : "zh";
  return [
    { key: "urban", name: T.urban.genre[l] },
    { key: "suspense", name: T.suspense.genre[l] },
  ];
}

export function templateFor(key, lang) {
  const t = T[key];
  if (!t) return null;
  const l = lang === "en" ? "en" : "zh";
  return {
    genre: t.genre[l], style: t.style[l],
    idea: t.idea[l], script: t.script[l],
  };
}
