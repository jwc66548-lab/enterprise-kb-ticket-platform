import Link from "next/link";

export default function NotFound() {
  return (
    <div className="page">
      <div className="card">
        <div className="empty">
          <div className="empty-icon">🧭</div>
          <div className="empty-title">页面不存在</div>
          <div className="empty-desc">你访问的页面可能已被移除或地址有误</div>
          <Link href="/" className="btn btn-primary" style={{ marginTop: 8 }}>
            返回平台概览
          </Link>
        </div>
      </div>
    </div>
  );
}
