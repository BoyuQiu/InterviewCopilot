"""合成语句，只核对检索与生成提示，不连接模型或网络。"""
import unittest

from copilot.engine import prompt_for, question_scope
from copilot.reference import technical_notes
from copilot.storage import Interview


def context(current, previous=""):
    return technical_notes((current + " " + previous).strip(), focus=current)


class ConditionContext(unittest.TestCase):
    def followup(self, *turns):
        session = Interview()
        for q in turns:
            session.question(q)["origin"] = "语音识别 · 自动问答"
        i = len(turns) - 1
        scope, follow, personal = question_scope(session, i)
        self.assertTrue(follow)
        self.assertFalse(personal)
        self.assertIn(turns[0], scope)
        notes, refs = technical_notes(scope, focus=turns[-1])
        self.assertTrue(notes)
        self.assertLessEqual(len(notes), 220)
        self.assertIn(notes, refs)
        prompt, reason = prompt_for(session, i, "short", "简洁", "", notes, False, prior_api="mock")
        self.assertFalse(reason)
        self.assertIn(notes, prompt)
        self.assertIn(turns[-1], prompt)
        return notes, refs, prompt

    def test_spoken_request_for_all_results_has_a_scope_boundary(self):
        from copilot.engine import Detector
        d = Detector()
        tail = "如果元素重复这么全部返回。"
        self.assertFalse(d.feed_many(tail, 0))
        self.assertTrue(d.feed_many("一个数组里面如何找最小值？", 4))
        self.assertFalse(d.feed_many("我就这么全部返回。", 5))
        self.assertEqual(d.feed_many(tail, 6), ["如果元素重复怎么全部返回？"])
        self.assertFalse(d.feed_many(tail, 56))
        d = Detector()
        d.feed_many("数组怎么查找？", 1)
        d.feed_many("换个话题", 2)
        self.assertFalse(d.feed_many(tail, 4))

    def test_resource_exhaustion_does_not_start_a_new_task(self):
        session = Interview()
        for q in ("并发写入怎样保证实时性？", "那池子里的槽位用完了怎么办？"):
            session.question(q)["origin"] = "语音识别 · 自动问答"
        scope, follow, personal = question_scope(session, 1)
        self.assertTrue(follow)
        self.assertFalse(personal)
        self.assertIn("并发写入", scope)
        session.question("那新公司的岗位满了怎么办？")
        self.assertNotIn("并发写入", question_scope(session, 2)[0])

    def test_group_constraint_needs_recent_domain_and_not_an_assertion(self):
        from copilot.engine import Detector
        s = "那这么保正每一个标签不会处理两次。"
        d = Detector()
        self.assertFalse(d.feed_many(s, 1))
        d.feed_many("怎么把每个标签出现的次数统计出来？", 2)
        self.assertFalse(d.feed_many("那这么做同一个标签就不会处理两次。", 3))
        self.assertEqual(d.feed_many(s, 5), ["那怎么保正每一个标签不会处理两次？"])
        d.feed_many("换个话题", 6)
        self.assertFalse(d.feed_many(s, 8))

    def test_fit_quality_does_not_determine_sensor_gain(self):
        session = Interview()
        session.question("压力测量读数和参考值有偏差，应该如何标定？")["origin"] = "语音识别 · 自动问答"
        prompt, reason = prompt_for(session, 0, "short", "简洁", "", "", False, prior_api="mock")
        self.assertFalse(reason)
        self.assertIn("不能推出斜率正确", prompt)

    def test_resource_prompts_preserve_physical_limits(self):
        session = Interview()
        session.question("消息队列写入带宽跟不上怎么办？")["origin"] = "语音识别 · 自动问答"
        prompt, reason = prompt_for(session, 0, "short", "简洁", "", "", False, prior_api="mock")
        self.assertFalse(reason)
        self.assertIn("容量与速率", prompt)
        self.assertIn("上游能配合", prompt)

    def test_short_resource_followup_and_split_transform(self):
        from copilot.engine import Detector
        d = Detector()
        d.feed_many("不同进程同时更新一个计数器，会发生什么？", 1)
        self.assertFalse(d.feed_many("如果只管其中一步。", 3))
        self.assertEqual(d.feed_many("可不可以。", 4), ["如果只管其中一步，可不可以？"])
        self.assertFalse(d.feed_many("能否把这个更新过程。", 6))
        self.assertEqual(d.feed_many("改成一次原子更新。", 8), ["能否把这个更新过程改成一次原子更新？"])
        self.assertFalse(d.feed_many("能不能把整个函数。", 11))
        self.assertEqual(d.feed_many("什么是带宽？", 14), ["什么是带宽？"])

    def test_file_collection_operation_and_short_question(self):
        from copilot.engine import Detector
        d = Detector()
        self.assertFalse(d.feed_many("目录下有大量文件。", 2))
        self.assertIn("文件", d.feed_many("为什么一次读一个很慢？", 3)[0])
        self.assertFalse(d.feed_many("那我想读取其中一份。", 4))
        self.assertEqual(d.feed_many("这么高效访问。", 6), ["那我想读取其中一份，怎么高效访问？"])
        self.assertFalse(d.feed_many("我平时是这么高效访问。", 8))

    def test_search_key_order_is_distinct_from_stored_position(self):
        session = Interview()
        session.question("一组记录按到达时间写入，怎样用编号快速查找？")["origin"] = "语音识别 · 自动问答"
        prompt, reason = prompt_for(session, 0, "short", "简洁", "", "", False, prior_api="mock")
        self.assertFalse(reason)
        self.assertIn("查找键有序", prompt)

    def test_resize_respects_display_goal(self):
        notes, refs, prompt = self.followup("怎样把位图缩小到原来一半？", "如果图上有细线，如何避免细节丢失？")
        self.assertIn("scikit-image.org", refs)
        self.assertIn("抗混叠", notes)
        self.assertIn("不增加原始信息", notes)
        self.assertIn("目标尺寸", prompt)
        self.assertNotRegex(notes, r"\d+\s*(倍|像素)")
        for q in ("文字识别的准确率怎么计算？", "照片如何备份？", "你的项目里如何缩小图片保留细节？",
                  "位图放大如何保持清晰度？"):
            self.assertNotIn("缩图与细节", context(q)[1])

    def test_resume_verifies_offset_and_validator(self):
        for q in ("怎样使 HTTP 范围请求安全？", "安装包下载到一半连接断开怎样恢复？"):
            note, refs = context(q)
            self.assertIn("section-13.1.5", refs)
            for marker in ("强 ETag", "没有实体标签", "强验证器", "Content-Range", "版本一致", "200"):
                self.assertIn(marker, note)
        for q in ("HTTP 的状态码范围有哪些？", "SFTP 分段下载怎么实现？", "串口接收中断如何处理？"):
            self.assertNotIn("HTTP 范围请求语义", context(q)[1])
        self.assertNotIn("HTTP 范围请求语义", context("那如何升级版本？", "HTTP 缓存怎么配置？")[1])
        self.assertNotIn("不支持范围下载", context("那如果不支持 HEAD 呢？", "HTTP 断点续传如何操作？")[0])

    def test_no_range_is_a_distinct_branch(self):
        note, refs, prompt = self.followup("分段下载时怎样重试？", "那如果对方不支持呢？")
        self.assertIn("section-8.8.3", refs)
        self.assertIn("整份下载", note)
        self.assertIn("不等同于文件摘要", note)
        self.assertIn("不足以证明", note)
        self.assertNotIn("bytes=N-", note)
        self.assertIn("版本标识、传输长度和内容摘要", prompt)

    def test_ranking_preserves_duplicates_and_replay_conditions(self):
        note, refs, prompt = self.followup(
            "数组里最大的五个怎么筛？", "如果内存装不下呢？", "那边界并列的元素要全部返回呢？")
        self.assertIn("heapq.nlargest", refs)
        self.assertIn("重复值也占名次", note)
        self.assertIn("等于阈值", note)
        self.assertIn("阈值未必改变", note)
        self.assertIn("第K大阈值不降", note)
        self.assertIn("第K小不升", note)
        self.assertIn("可重读", note)
        self.assertIn("不可重读", note)
        self.assertNotIn("优先考虑一遍扫描", prompt)
        self.assertIn("输出规模", prompt)
        self.assertIn("取最小反之", context("Top-K 里同分怎么处理？")[0])
        for q in ("数据库分组后前五名并列该用哪个窗口函数？", "如何处理并列的两段接口？",
                  "词频最高的三个出现次数并列，怎样统计？", "数组里最大的三个数该怎么找？"):
            self.assertNotIn("顺序统计", context(q)[1])

    def test_debounce_defers_waiting_without_borrowing_other_interrupts(self):
        prior = "机械开关如何去抖？"
        note, refs, prompt = self.followup(prior, "要是不能在中断里忙等，怎么解决？")
        self.assertIn("按键软件消抖", refs)
        self.assertIn("attachInterrupt", refs)
        self.assertIn("主循环", note)
        self.assertIn("重新计时", note)
        self.assertIn("上报一次", note)
        self.assertIn("阻塞限制", prompt)
        self.assertIn("按键软件消抖", context("如果 ISR 内不能延时呢？", prior)[1])
        for q in ("工作线程不想等待，怎么办？", "如果任务不能阻塞，怎么处理？",
                  "在串口中断里不能等待怎么做？", "如果定时器中断不能阻塞呢？",
                  "如果不想在中断里等待其他线程呢？", "线程调度抖动怎么测？", "那换成硬件呢？"):
            self.assertNotIn("按键软件消抖", context(q, prior)[1])
        for subject in ("", "网页按钮怎么防抖？", "串口接收如何配置？"):
            self.assertNotIn("按键软件消抖", context("如果不允许在中断里延时怎么办？", subject)[1])


if __name__ == "__main__":
    unittest.main()
