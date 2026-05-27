import os

from flask import Flask, render_template, request, redirect, url_for, flash
from flask_sqlalchemy import SQLAlchemy
from flask_login import (
    LoginManager,
    UserMixin,
    login_user,
    login_required,
    logout_user,
    current_user
)
from azure.storage.blob import BlobServiceClient, generate_blob_sas, BlobSasPermissions
from datetime import datetime, timedelta

from pyodbc import IntegrityError
from werkzeug.security import generate_password_hash, check_password_hash
from urllib.parse import quote_plus
from PIL import Image
import io

app = Flask(__name__)



DB_CONN_STR = os.environ.get('SQL_CONNECTION_STRING ')
STORAGE_CONN_STR = os.environ.get('AZURE_STORAGE_CONNECTION_STRING')
#STORAGE_CONN_STR = "DefaultEndpointsProtocol=https;AccountName=mhka;AccountKey=U54m4G76QXcJFm/Az1fJHMUN5HJ9hutIAf+8DiVNn1n1NYMlsLxG8dkf9Mnhv97S6Vb5fGMUJei5+AStPgMxqg==;EndpointSuffix=core.windows.net"
CONTAINER_NAME = 'userfiles'
ALLOWED_EXTENSIONS = {
    'png',
    'jpg',
    'jpeg',
    'gif',
    'webp'
}

app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY')
#app.config['SECRET_KEY'] = "Studia123!"
app.config['SQLALCHEMY_DATABASE_URI'] = f"mssql+pyodbc:///?odbc_connect={DB_CONN_STR}"
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024
blob_service_client = BlobServiceClient.from_connection_string(STORAGE_CONN_STR)

db = SQLAlchemy(app)

login_manager = LoginManager()
login_manager.init_app(app)

login_manager.login_view = "login"

class User(UserMixin, db.Model):
    __tablename__ = 'Users'

    Id = db.Column(db.Integer, primary_key=True)
    Username = db.Column(db.String(50), unique=True, nullable=False)
    PasswordHash = db.Column(db.String(255), nullable=False)

    def get_id(self):
        return str(self.Id)


class File(db.Model):
    __tablename__ = 'Files'
    
    Id = db.Column(db.Integer, primary_key=True)
    
    UserId = db.Column(
        db.Integer,
        db.ForeignKey('Users.Id')
    )
    
    OriginalFileName = db.Column(db.String(255))
    
    BlobName = db.Column(db.String(255))

    UploadDate = db.Column(
        db.DateTime, 
        default=datetime.utcnow
        )

    ThumbnailBlobName = db.Column(db.String(255))

def allowed_file(filename):

    return(
        '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS
    )

@app.errorhandler(413)
def too_large(e):
    flash("The file is too large! The current limit is 16 MB.")

    return redirect(url_for('dashboard'))

@login_manager.user_loader

def load_user(user_id):
    return User.query.get(int(user_id))

@app.route('/')
def index():
    return redirect(url_for('login'))

@app.route('/register', methods=['GET', 'POST'])

def register():
    if request.method == 'POST':

        username = request.form['username']
        password = request.form['password']

        existing_user = User.query.filter_by(Username=username).first()

        if existing_user:
            flash("That account already exists!")
            return redirect(url_for('register'))

        hashed_password = generate_password_hash(password)

        user = User(
            Username=username,
            PasswordHash=hashed_password
        )

        try:

            db.session.add(user)
            db.session.commit()

            flash("Account created successfully!")

            return redirect(url_for('login'))

        except IntegrityError:

            db.session.rollback()

            flash("That account already exists!")
            return redirect(url_for('register'))

    return render_template('register.html')

@app.route('/login', methods=['GET', 'POST'])
def login():

    if request.method == 'POST':

        username = request.form['username']
        password = request.form['password']

        user = User.query.filter_by(Username=username).first()

        if user and check_password_hash(user.PasswordHash, password):

            login_user(user)

            return redirect(url_for('dashboard'))
        flash("This account does not exist.")

    return render_template('login.html')


@app.route('/dashboard')
@login_required
def dashboard():

    user_files = File.query.filter_by(
        UserId=current_user.Id
    ).all()
    
    return render_template(
        'dashboard.html',
        username=current_user.Username,
        files=user_files
    )


@app.route('/logout')
@login_required
def logout():

    logout_user()

    return redirect(url_for('login'))


@app.route('/upload', methods=['POST'])
@login_required
def upload():
    
    file = request.files['file']
   
    if file.filename == '':
        flash("No file selected!")
        return redirect(url_for('dashboard'))

    if not allowed_file(file.filename):
        flash("File extension not supported!")
        return redirect(url_for('dashboard'))

    blob_name = (
        f"{current_user.Id}_"
        f"{datetime.utcnow().strftime('%Y%m%d%H%M%S')}_"
        f"{file.filename}"
    )
   
    try:
        
        blob_client = blob_service_client.get_blob_client(
            container=CONTAINER_NAME,
            blob=blob_name
        )
    
        blob_client.upload_blob(file)
  
        file.seek(0)
    
        image = Image.open(file)
  
        image.thumbnail((300,300))

        thumb_io = io.BytesIO()

        image.save(thumb_io, format=image.format)

        thumb_io.seek(0)

        thumbnail_blob_name = f"thumb_{blob_name}"

        thumbnail_blob_client = blob_service_client.get_blob_client(
            container=CONTAINER_NAME,
            blob=thumbnail_blob_name
        )

        thumbnail_blob_client.upload_blob(
            thumb_io,
            overwrite=True
        )

        new_file = File(
            UserId=current_user.Id,
            OriginalFileName=file.filename,
            BlobName=blob_name,
            UploadDate = datetime.utcnow(),
            ThumbnailBlobName=thumbnail_blob_name
        )

        db.session.add(new_file)
        db.session.commit()
        flash("File uploaded successfully!")
        
    except Exception as e:
        
        flash(f"An error occured during upload: {str(e)}")
        
    return redirect(url_for('dashboard'))


@app.route('/download/<int:file_id>')
@login_required
def download_file(file_id):

    file = File.query.get_or_404(file_id)

    if file.UserId != current_user.Id:
        flash("Access denied!")
        return redirect(url_for('dashboard'))

    try:

        sas_token = generate_blob_sas(
            account_name = blob_service_client.account_name,
            container_name= CONTAINER_NAME,
            blob_name=file.BlobName,
            account_key=blob_service_client.credential.account_key,
            permission=BlobSasPermissions(read=True),
            expiry=datetime.utcnow() + timedelta(minutes=10)
        )

        download_url = (
            f"https://{blob_service_client.account_name}"
            f".blob.core.windows.net/"
            f"{CONTAINER_NAME}/"
            f"{file.BlobName}"
            f"?{sas_token}"
        )

        return redirect(download_url)

    except Exception as e:

        flash(str(e))
        return redirect(url_for('dashboard'))


@app.route('/delete/<int:file_id>', methods=['POST'])
@login_required
def delete_file(file_id):

    file = File.query.get_or_404(file_id)

    if file.UserId != current_user.Id:

        flash("Access denied!")

        return redirect(url_for('dashboard'))

    try:

        blob_client = blob_service_client.get_blob_client(
            container=CONTAINER_NAME,
            blob=file.BlobName
        )

        blob_client.delete_blob()

        db.session.delete(file)
        db.session.commit()

        flash("The file was deleted!")

    except Exception as e:
        flash(str(e))

    return redirect(url_for('dashboard'))


@app.route('/thumbnail/<int:file_id>')
@login_required
def thumbnail(file_id):

    file = File.query.get_or_404(file_id)

    if file.UserId != current_user.Id:
        return "Forbidden", 403

    sas_token = generate_blob_sas(
        account_name=blob_service_client.account_name,
        container_name=CONTAINER_NAME,
        blob_name=file.ThumbnailBlobName,
        account_key=blob_service_client.credential.account_key,
        permission=BlobSasPermissions(read=True),
        expiry=datetime.utcnow() + timedelta(minutes=10)
    )

    thumbnail_url = (
        f"https://{blob_service_client.account_name}"
        f".blob.core.windows.net/"
        f"{CONTAINER_NAME}/"
        f"{file.ThumbnailBlobName}"
        f"?{sas_token}"
    )

    return redirect(thumbnail_url)


@app.route('/delete-account', methods=['POST'])
@login_required
def delete_account():

    try:

        user_files = File.query.filter_by(
            UserId = current_user.Id
        ).all()

        for file in user_files:

            blob_client = blob_service_client.get_blob_client(
                container=CONTAINER_NAME,
                blob=file.BlobName
            )

            try:

                blob_client.delete_blob()

            except Exception as e:
                print(f"Error while deleting blob: {e}")

            if file.ThumbnailBlobName:

                thumb_blob_client = blob_service_client.get_blob_client(
                    container=CONTAINER_NAME,
                    blob=file.ThumbnailBlobName
                )

                try:

                    thumb_blob_client.delete_blob()

                except Exception as e:
                    print(f"Error deleting thumbnail: {e}")

        File.query.filter_by(
            UserId=current_user.Id
        ).delete()

        user = User.query.get(current_user.Id)

        logout_user()

        db.session.delete(user)

        db.session.commit()

        flash("The account has been deleted!")

        return redirect(url_for('login'))

    except Exception as e:

        db.session.rollback()

        flash(f"Error deleting account: {str(e)}")

        return redirect(url_for('dashboard'))




if __name__ == '__main__':
    app.run(debug=True)