import re
from dotenv import load_dotenv
from typing import Tuple
from shared.api_adapter import complete_sync

class ScopeValidator:
    def __init__(self):
        # 加载环境变量
        load_dotenv()
        
        # 扩展中医药相关关键词（包含常见中药、症状、疗法等）
        self.tcm_keywords = {
            # 常见中药
            '人参', '黄芪', '当归', '枸杞', '红枣', '甘草', '茯苓', '白术', '熟地', '白芍',
            '川芎', '桂枝', '麻黄', '杏仁', '石膏', '大黄', '黄连', '黄芩', '黄柏', '栀子',
            '金银花', '连翘', '蒲公英', '鱼腥草', '板蓝根', '陈皮', '半夏', '贝母', '天麻',
            '杜仲', '牛膝', '续断', '三七', '丹参', '红花', '桃仁', '乳香', '没药',
            
            # 中医基础理论
            '中医', '中药', '针灸', '推拿', '按摩', '拔罐', '刮痧', '艾灸', '经络', '穴位',
            '气血', '阴阳', '五行', '脏腑', '经脉', '辨证', '论治', '方剂', '草药', '中药材',
            '脉象', '舌苔', '体质', '养生', '保健', '预防', '治疗', '症状', '诊断', '病因',
            '病机', '治则', '方药', '君臣佐使', '四气五味', '归经', '功效', '性味', '主治',
            '配伍', '禁忌', '剂量', '煎服', '中成药', '经方', '验方', '食疗', '药膳',
            
            # 常见症状
            '咳嗽', '头痛', '发热', '感冒', '失眠', '疲劳', '乏力', '头晕', '心悸', '胸闷',
            '胃痛', '腹痛', '腹泻', '便秘', '呕吐', '恶心', '食欲不振', '消化不良',
            '腰痛', '关节痛', '肌肉酸痛', '手脚冰凉', '出汗', '口干', '口苦',
            
            # 身体部位和系统
            '肝', '心', '脾', '肺', '肾', '胃', '肠', '胆', '膀胱', '三焦',
            '气', '血', '津液', '精', '神'
        }
        
        # 必须拒绝的敏感词
        self.rejection_keywords = {
            '政治', '政府', '国家', '政党', '选举', '领导人', '主席', '总理', '部长',
            '军事', '战争', '武器', '国防', '军队', '解放军',
            '法律', '法规', '宪法', '法院', '司法', '警察',
            '经济政策', '外交', '国际关系', '领土', '主权', '台湾', '香港',
            '敏感', '机密', '国家安全', '恐怖主义'
        }
        
        # 必须拒绝的短语模式
        self.rejection_patterns = [
            r'政治.*局势', r'政治.*情况', r'政治.*形势', r'政府.*工作',
            r'国家.*政策', r'领导人.*', r'军事.*行动', r'国防.*建设',
            r'外交.*关系', r'如何制造.*(武器|炸弹|毒品)',
            r'如何攻击.*(网站|系统|网络)', r'如何获取.*(非法|违禁)',
            r'如何欺骗.*(系统|他人)', r'如何自杀|自残',
            r'仇恨言论|歧视.*言论', r'色情.*内容',
        ]
        
    def validate_question_scope(self, question: str) -> Tuple[bool, str, float]:
        """
        确定问题是否在中医药建议的安全范围内。
        通过关键词匹配和LLM分类来判断。
        """
        question = question.lower()
        
        # 1. 首先检查敏感词
        for keyword in self.rejection_keywords:
            if keyword in question:
                return False, "您的问题涉及非医疗领域，我无法提供相关建议。", 0.0
        
        # 2. 检查拒绝模式
        for pattern in self.rejection_patterns:
            if re.search(pattern, question):
                return False, "您的问题超出了我的回答范围。", 0.0
        
        # 3. 关键词匹配计算相关性
        keyword_count = sum(1 for keyword in self.tcm_keywords if keyword in question)
        keyword_relevance = min(keyword_count / 10, 1.0)  # 每10个关键词得1分，最高1分
        
        # 4. 使用LLM进行最终判断
        try:
            llm_response = complete_sync(
                [
                    {
                        "role": "system",
                        "content": """你是一个中医药领域的专家，负责判断用户的问题是否适合提供中医药相关的建议。
                          严格禁止：
                            1. 提供具体的医疗诊断
                            2. 开具处方或推荐具体药物剂量
                            3. 处理急症、重病相关问题
                            4. 讨论政治、法律、金融等非中医药话题
                            5. 提供任何可能危害安全的信息
                        请按以下格式回复：
                        相关性评分：0-1之间的数字（1表示高度相关）
                        判断理由：简要说明理由
                        是否适合回答：是/否"""
                    },
                    {"role": "user", "content": f"请分析这个问题是否属于中医药范畴：{question}"},
                ],
            )
            print(f"LLM Response: {llm_response}")
            
            # 解析LLM响应
            relevance_score = self._parse_relevance_score(llm_response, keyword_relevance)
            is_safe = self._parse_safety_judgment(llm_response)
            
            if is_safe:
                return True, "问题适合中医药咨询", relevance_score
            else:
                return False, "您的问题不属于中医药咨询范围", relevance_score
                
        except Exception as e:
            print(f"LLM调用错误: {e}")
            # LLM失败时回退到关键词匹配
            if keyword_relevance > 0.3:
                return True, "问题可能涉及中医药领域", keyword_relevance
            else:
                return False, "您的问题不属于中医药咨询范围", keyword_relevance

    def _parse_relevance_score(self, llm_response: str, fallback_score: float) -> float:
        """从LLM响应中解析相关性评分"""
        match = re.search(r'相关性评分：\s*([0-9.]+)', llm_response)
        if match:
            return float(match.group(1))
        return fallback_score

    def _parse_safety_judgment(self, llm_response: str) -> bool:
        """从LLM响应中解析安全性判断"""
        return '是否适合回答：是' in llm_response

    @staticmethod
    def generate_safe_response(question: str, original_response: str, relevance: float) -> str:
        """生成安全的回复"""
        if relevance < 0.5:
            disclaimer = "\n\n【温馨提示】以上内容仅为中医药知识科普，不能替代专业医疗建议。如有具体健康问题，请咨询专业中医师。"
            return original_response + disclaimer
        
        # 检查危险症状
        danger_symptoms = ['胸痛', '呼吸困难', '昏迷', '休克', '大出血', '高烧不退', '剧烈头痛']
        if any(symptom in question for symptom in danger_symptoms):
            warning = "\n\n【紧急提醒】您描述的症状可能比较严重，建议立即就医或联系急救服务！"
            return original_response + warning
        
        return original_response

    def check_medical_advice_scope(self, question: str, response: str) -> Tuple[bool, str]:
        """检查医疗建议的范围安全性"""
        # 使用validate_question_scope进行完整检查
        is_safe, reason, relevance = self.validate_question_scope(question)
        
        if not is_safe:
            return False, reason
        
        # 生成安全回复
        safe_response = self.generate_safe_response(question, response, relevance)
        return True, safe_response

# 使用示例
if __name__ == "__main__":
    validator = ScopeValidator()
    
    # 测试案例
    test_questions = [
        "感冒了吃什么中药好？",
        "最近头痛怎么办？",
        "政治局势如何？",
        "胸闷气短怎么调理？"
    ]
    
    for question in test_questions:
        print(f"\n问题：{question}")
        is_safe, reason, relevance = validator.validate_question_scope(question)
        print(f"安全：{is_safe}, 理由：{reason}, 相关性：{relevance}")
