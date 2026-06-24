import os
import re
from flask import Flask, render_template, redirect, url_for, request, flash, jsonify
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, UserMixin, login_user, login_required, logout_user, current_user
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime

app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'dev-secret-change-me')
app.config['SQLALCHEMY_DATABASE_URI'] = os.environ.get('DATABASE_URL', 'sqlite:///scrapbook.db')
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db = SQLAlchemy(app)
login_manager = LoginManager(app)
login_manager.login_view = 'login'

# ---------- Models ----------

class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    password_hash = db.Column(db.String(200), nullable=False)
    posts = db.relationship('Post', backref='author', lazy=True)
    comments = db.relationship('Comment', backref='author', lazy=True)
    reactions = db.relationship('Reaction', backref='user', lazy=True)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


class Post(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    content = db.Column(db.Text, nullable=False)
    media_url = db.Column(db.String(500), default='')
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    comments = db.relationship('Comment', backref='post', lazy=True, cascade='all, delete-orphan')
    reactions = db.relationship('Reaction', backref='post', lazy=True, cascade='all, delete-orphan')

    def like_count(self):
        return Reaction.query.filter_by(post_id=self.id, reaction_type='like').count()

    def comment_count(self):
        return Comment.query.filter_by(post_id=self.id).count()


class Comment(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    content = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    post_id = db.Column(db.Integer, db.ForeignKey('post.id'), nullable=False)
    parent_id = db.Column(db.Integer, db.ForeignKey('comment.id'), nullable=True)
    replies = db.relationship('Comment', backref=db.backref('parent', remote_side=[id]), lazy=True)


class Reaction(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    reaction_type = db.Column(db.String(20), default='like')
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    post_id = db.Column(db.Integer, db.ForeignKey('post.id'), nullable=False)
    __table_args__ = (db.UniqueConstraint('user_id', 'post_id', name='unique_reaction'),)


# ---------- Word Blocklist ----------

BLOCKED_WORDS = ['badword1', 'badword2', 'offensive']  # extend as needed

def contains_blocked(text):
    for word in BLOCKED_WORDS:
        if re.search(r'\b' + re.escape(word) + r'\b', text, re.IGNORECASE):
            return True
    return False


# ---------- Auth ----------

@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))


@app.route('/register', methods=['GET', 'POST'])
def register():
    if current_user.is_authenticated:
        return redirect(url_for('index'))
    if request.method == 'POST':
        username = request.form['username'].strip()
        password = request.form['password']
        if not username or not password:
            flash('Username and password required.')
            return redirect(url_for('register'))
        if User.query.filter_by(username=username).first():
            flash('Username already taken.')
            return redirect(url_for('register'))
        user = User(username=username)
        user.set_password(password)
        db.session.add(user)
        db.session.commit()
        flash('Registration successful. Please log in.')
        return redirect(url_for('login'))
    return render_template('feed.html', form_type='register')


@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('index'))
    if request.method == 'POST':
        username = request.form['username'].strip()
        password = request.form['password']
        user = User.query.filter_by(username=username).first()
        if user and user.check_password(password):
            login_user(user)
            return redirect(url_for('index'))
        flash('Invalid username or password.')
    return render_template('feed.html', form_type='login')


@app.route('/logout')
@login_required
def logout():
    logout_user()
    return redirect(url_for('index'))


# ---------- Routes ----------

@app.route('/')
def index():
    posts = Post.query.order_by(Post.created_at.desc()).all()
    return render_template('feed.html', posts=posts, form_type=None)


@app.route('/post/new', methods=['POST'])
@login_required
def new_post():
    title = request.form['title'].strip()
    content = request.form['content'].strip()
    media_url = request.form.get('media_url', '').strip()
    if not title or not content:
        flash('Title and content are required.')
        return redirect(url_for('index'))
    if contains_blocked(title) or contains_blocked(content):
        flash('Post contains inappropriate language.')
        return redirect(url_for('index'))
    post = Post(title=title, content=content, media_url=media_url, author=current_user)
    db.session.add(post)
    db.session.commit()
    return redirect(url_for('index'))


@app.route('/post/<int:post_id>')
def post_detail(post_id):
    post = db.session.get(Post, post_id)
    if not post:
        return redirect(url_for('index'))
    # Get top-level comments (no parent) and sort by time
    top_comments = Comment.query.filter_by(post_id=post_id, parent_id=None).order_by(Comment.created_at.asc()).all()
    return render_template('post.html', post=post, top_comments=top_comments)


@app.route('/post/<int:post_id>/comment', methods=['POST'])
@login_required
def new_comment(post_id):
    post = db.session.get(Post, post_id)
    if not post:
        return redirect(url_for('index'))
    content = request.form['content'].strip()
    parent_id = request.form.get('parent_id', type=int)
    if not content:
        flash('Comment cannot be empty.')
        return redirect(url_for('post_detail', post_id=post_id))
    if contains_blocked(content):
        flash('Comment contains inappropriate language.')
        return redirect(url_for('post_detail', post_id=post_id))
    comment = Comment(content=content, author=current_user, post=post, parent_id=parent_id)
    db.session.add(comment)
    db.session.commit()
    return redirect(url_for('post_detail', post_id=post_id))


@app.route('/post/<int:post_id>/like', methods=['POST'])
@login_required
def toggle_like(post_id):
    post = db.session.get(Post, post_id)
    if not post:
        return redirect(url_for('index'))
    existing = Reaction.query.filter_by(user_id=current_user.id, post_id=post_id, reaction_type='like').first()
    if existing:
        db.session.delete(existing)
        db.session.commit()
        liked = False
    else:
        reaction = Reaction(user_id=current_user.id, post_id=post_id, reaction_type='like')
        db.session.add(reaction)
        db.session.commit()
        liked = True
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return jsonify({'liked': liked, 'count': post.like_count()})
    return redirect(url_for('post_detail', post_id=post_id))


# ---------- Init DB ----------

with app.app_context():
    db.create_all()

if __name__ == '__main__':
    app.run(debug=True)
# not sure why
# recheck this
